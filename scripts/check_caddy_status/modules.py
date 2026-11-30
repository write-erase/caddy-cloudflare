import json
from datetime import datetime, timezone

import requests

from .config import MODULE_VERSIONS_FILE, MODULES
from .http_client import request_with_retry
from .logger import log

GO_PROXY = "https://proxy.golang.org"


def _escape_module_path(path):
    """Go module proxy case-encoding: each uppercase letter becomes '!' + lowercase."""
    return "".join("!" + c.lower() if c.isupper() else c for c in path)


def get_latest_module_version(module):
    """Returns the version Go resolves for `module@latest` (what xcaddy builds),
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


def load_module_versions():
    """Loads the module version tracking file. Returns empty state if missing/invalid."""
    try:
        with open(MODULE_VERSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if data.get("modules"):
                return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"last_changed": "", "modules": {}}


def save_module_versions(state, dry_run=False):
    """Saves the module version tracking file."""
    if dry_run:
        log.info(f"  [DRY-RUN] Would save module versions to {MODULE_VERSIONS_FILE}")
        return

    state["last_changed"] = datetime.now(timezone.utc).isoformat()
    try:
        with open(MODULE_VERSIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
            f.write("\n")
        log.info(f"  Saved module versions to {MODULE_VERSIONS_FILE}")
    except OSError as e:
        log.error(f"Failed to save module versions: {e}")


def check_module_updates():
    """Checks whether any built-in module has a newer version than the last build used.

    A module counts as changed when the version Go resolves for it differs from the
    recorded one, including modules that have no record yet (newly added).

    Returns:
        tuple: (modules_changed, changed_module_names, updated_state, state_changed)
        state_changed is True when the tracking file should be saved and committed.
    """
    stored = load_module_versions()
    stored_modules = stored.get("modules", {})
    is_first_run = not stored_modules
    updated_state = {"last_changed": stored.get("last_changed", ""), "modules": {}}
    changed_modules = []

    for mod in MODULES:
        module_name = mod["module"]
        repo = mod["repo"]
        log.info(f"  Checking module: {module_name}")

        version = get_latest_module_version(module_name)
        if not version:
            log.warn(f"  Could not look up {module_name}, keeping its previous record")
            if module_name in stored_modules:
                updated_state["modules"][module_name] = stored_modules[module_name]
            continue

        updated_state["modules"][module_name] = {"repo": repo, "version": version}
        stored_version = stored_modules.get(module_name, {}).get("version", "")

        if is_first_run:
            log.info(f"    First run — recorded {version}")
        elif version != stored_version:
            changed_modules.append(module_name)
            log.info(f"    CHANGED: {stored_version or '(not tracked)'} -> {version}")
        else:
            log.info(f"    Unchanged: {version}")

    state_changed = updated_state["modules"] != stored_modules

    if is_first_run:
        log.info("  First run — recorded versions, triggering build to ensure image is fresh")
        return True, ["first_run"], updated_state, state_changed

    return len(changed_modules) > 0, changed_modules, updated_state, state_changed
