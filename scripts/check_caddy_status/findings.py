"""Decides whether pending updates fix a serious finding in the published image.

The release check workflow writes two files before the script runs (in INSPECT_DIR):

- trivy-<platform>.json: Trivy findings in the published image that have a fix,
  limited to CRITICAL, HIGH and UNKNOWN severity (new CVEs are often unscored)
- apk-upgradable.txt: `apk list --upgradable` output from the published image

A finding is urgent when its fix is installable now: for an Alpine package, the
package has an upgrade available; for a Go module, a newer version of it is
pending; for the Go standard library, a newer Go is out.
"""

import glob
import json
import os
import re

from .logger import log

URGENT_SEVERITIES = {"CRITICAL", "HIGH", "UNKNOWN"}
INSPECT_DIR = os.environ.get("INSPECT_DIR", "")

# "busybox-binsh-1.37.0-r22 x86_64 {busybox} (GPL-2.0-only) [upgradable from: ...]"
_APK_LINE = re.compile(r"^(?P<name>\S+?)-\d\S*-r\d+\s+\S+\s+\{(?P<origin>[^}]+)\}")


def load_findings():
    """Returns the fixable urgent findings Trivy reported, or None if no scan result was readable."""
    files = sorted(glob.glob(os.path.join(INSPECT_DIR, "trivy-*.json"))) if INSPECT_DIR else []
    findings, read_any = [], False
    for path in files:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            log.warn(f"  Could not read {os.path.basename(path)}: {e}")
            continue
        read_any = True
        for result in data.get("Results") or []:
            for v in result.get("Vulnerabilities") or []:
                findings.append({
                    "id": v.get("VulnerabilityID", "?"),
                    "pkg": v.get("PkgName", ""),
                    "severity": (v.get("Severity") or "UNKNOWN").upper(),
                    "fixed": v.get("FixedVersion", ""),
                    "os": result.get("Class") == "os-pkgs",
                    "go": result.get("Type") == "gobinary",
                })
    return findings if read_any else None


def load_apk_upgradable():
    """Returns {"names": set, "origins": set} of Alpine packages with upgrades, or None if unknown."""
    path = os.path.join(INSPECT_DIR, "apk-upgradable.txt") if INSPECT_DIR else ""
    if not path or not os.path.exists(path):
        return None
    names, origins = set(), set()
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            m = _APK_LINE.match(line.strip())
            if m:
                names.add(m.group("name"))
                origins.add(m.group("origin"))
    return {"names": names, "origins": origins}


def urgent_fixes(findings, go_changed, changed_modules, apk):
    """Lists findings a rebuild today would fix, one per CVE, e.g.
    'CVE-2026-38754 (high) in busybox, busybox-binsh, ssl_client'."""
    upgradable = apk["names"] | apk["origins"] if apk else set()
    urgent = {}
    for v in findings or []:
        if v["severity"] not in URGENT_SEVERITIES or not v["fixed"]:
            continue
        fixable_now = (
            (v["os"] and v["pkg"] in upgradable)
            or (v["go"] and v["pkg"] == "stdlib" and go_changed)
            or (v["go"] and v["pkg"] in changed_modules)
        )
        if fixable_now:
            entry = urgent.setdefault(v["id"], {"severity": v["severity"].lower(), "pkgs": set()})
            entry["pkgs"].add(v["pkg"])
    return [f"{cve} ({e['severity']}) in {', '.join(sorted(e['pkgs']))}" for cve, e in sorted(urgent.items())]
