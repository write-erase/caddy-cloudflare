"""Tracks the versions that go into the Caddy binary and reports what changed.

Three kinds of versions are tracked in module-versions.json:

- modules: the Caddy plugins built into the image (see config.MODULES)
- security_modules: Go modules every build forces to their newest release
  (see security-modules.txt)
- go: the newest stable Go toolchain, which every build uses

The file records what the LAST BUILD used: the build workflow saves it after each
successful build (python -m check_caddy_status --record). A newer version than the
recorded one is a pending update; the release check decides when to rebuild for it.
"""

import json
import re
from datetime import datetime, timezone

import requests

from .config import GO_PROXY, GO_RELEASES_URL, MODULE_VERSIONS_FILE, MODULES, SECURITY_MODULES_FILE
from .http_client import request_with_retry
from .logger import log


def _escape_module_path(path):
    """Go module proxy case-encoding: each uppercase letter becomes '!' + lowercase."""
    return "".join("!" + c.lower() if c.isupper() else c for c in path)


def get_latest_module_version(module):
    """Returns the version Go resolves for `module@latest` (what the build uses),
    e.g. 'v0.2.2' or a pseudo-version for untagged modules. None on failure.
    """
    url = f"{GO_PROXY}/{_escape_module_path(module)}/@latest"
    try:
        response = request_with_retry(url, timeout=30)
        response.raise_for_status()
        return response.json().get("Version") or None
    except (requests.exceptions.RequestException, json.JSONDecodeError) as e:
        log.warn(f"Failed to look up latest version of {module}: {e}")
        return None


def get_latest_go_version():
    """Returns the newest stable Go release (e.g. 'go1.27.5'), as the build picks it. None on failure."""
    try:
        response = request_with_retry(GO_RELEASES_URL, timeout=30)
        response.raise_for_status()
        releases = response.json()
        return releases[0].get("version") if releases else None
    except (requests.exceptions.RequestException, json.JSONDecodeError, IndexError, AttributeError) as e:
        log.warn(f"Failed to look up the latest Go release: {e}")
        return None


def load_security_modules():
    """Reads the security module list, skipping blank lines and comments."""
    try:
        with open(SECURITY_MODULES_FILE, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]
    except OSError as e:
        log.warn(f"Could not read {SECURITY_MODULES_FILE}: {e}")
        return []


def load_module_versions():
    """Loads the version tracking file. Returns empty state if missing/invalid."""
    try:
        with open(MODULE_VERSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def save_module_versions(state, dry_run=False):
    """Saves the version tracking file."""
    if dry_run:
        log.info(f"  [DRY-RUN] Would save versions to {MODULE_VERSIONS_FILE}")
        return

    state["last_changed"] = datetime.now(timezone.utc).isoformat()
    try:
        with open(MODULE_VERSIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
            f.write("\n")
        log.info(f"  Saved versions to {MODULE_VERSIONS_FILE}")
    except OSError as e:
        log.error(f"Failed to save versions: {e}")


def _check_versions(names, lookup, stored):
    """Looks up each name and compares it to its stored version.

    Returns (records, changes): records maps name -> version for the new state (a failed
    lookup keeps the stored version), changes lists (name, old, new) for differences,
    including names that had no record yet.
    """
    records, changes = {}, []
    for name in names:
        version = lookup(name)
        old = stored.get(name, "")
        if not version:
            log.warn(f"    Could not look up {name}, keeping its previous record")
            if old:
                records[name] = old
            continue
        records[name] = version
        if version != old:
            changes.append((name, old, version))
            log.info(f"    CHANGED {name}: {old or '(not tracked)'} -> {version}")
        else:
            log.info(f"    Unchanged {name}: {version}")
    return records, changes


def _describe(changes, short=False):
    """Formats changes as 'name old → new'. short=True names plugins by their repo name."""
    return [f"{name.rsplit('/', 1)[-1] if short else name} {old or 'new'} → {new}" for name, old, new in changes]


def parse_go_replaces(flags):
    """Turns the build's '--replace m=m@v ...' flags into {module: version}."""
    return dict(re.findall(r"--replace\s+(\S+?)=\S+?@(\S+)", flags or ""))


def check_version_updates(built_go=None, built_security=None):
    """Checks plugins, Go and security modules against the tracking file.

    built_go / built_security: the exact versions a build just used (record mode);
    anything not given is looked up as the build would resolve it.

    Returns a dict:
        plugin_details:     changes to the Caddy plugins (list of strings)
        dependency_details: changes to Go or the security modules (list of strings)
        first_run:          True when no plugin versions were recorded yet
        go_changed:         True when a newer Go than the recorded one is out
        changed_modules:    module paths (plugins and security modules) with newer versions
        state:              the new tracking state
        state_changed:      True when the tracking file should be saved and committed

    A section with no record yet (first run, or a newly added section) is recorded
    without counting as a change, so adding tracking doesn't force a rebuild by itself.
    """
    stored = load_module_versions()

    # Plugins, stored as {"module": {"repo": ..., "version": ...}}
    log.info("  Plugin modules:")
    stored_plugins = {
        name: entry.get("version", "") for name, entry in stored.get("modules", {}).items() if isinstance(entry, dict)
    }
    first_run = not stored_plugins
    plugin_records, plugin_changes = _check_versions(
        [m["module"] for m in MODULES], get_latest_module_version, stored_plugins
    )
    repos = {m["module"]: m["repo"] for m in MODULES}
    plugins = {name: {"repo": repos[name], "version": v} for name, v in plugin_records.items()}

    # Security modules, stored as {"module": "version"}
    log.info("  Security modules:")
    stored_security = stored.get("security_modules")
    security_records, security_changes = _check_versions(
        load_security_modules(),
        (lambda m: built_security.get(m) or get_latest_module_version(m)) if built_security else get_latest_module_version,
        stored_security or {},
    )
    if not stored_security:
        security_changes = []  # nothing recorded yet: record without rebuilding

    # Go toolchain, stored as "go1.27.5"
    log.info("  Go toolchain:")
    stored_go = stored.get("go")
    go_records, go_changes = _check_versions(
        ["Go"], lambda _: built_go or get_latest_go_version(), {"Go": stored_go or ""}
    )
    if not stored_go:
        go_changes = []  # nothing recorded yet: record without rebuilding

    state = {
        "last_changed": stored.get("last_changed", ""),
        "go": go_records.get("Go", stored_go or ""),
        "modules": plugins,
        "security_modules": security_records,
    }
    compare = lambda d: {k: v for k, v in d.items() if k != "last_changed"}
    state_changed = compare(state) != compare(stored)

    return {
        "plugin_details": [] if first_run else _describe(plugin_changes, short=True),
        "dependency_details": _describe(go_changes) + _describe(security_changes),
        "first_run": first_run,
        "go_changed": bool(go_changes),
        "changed_modules": {name for name, _, _ in plugin_changes + security_changes},
        "state": state,
        "state_changed": state_changed,
    }
