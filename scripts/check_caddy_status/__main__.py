"""Entrypoint for the Caddy release and rebuild checker.

Usage:
    python -m check_caddy_status            daily check: decide whether to rebuild now
    python -m check_caddy_status --dry-run  same, without setting outputs
    python -m check_caddy_status --record   after a build: save the versions it used

Rebuild timing:
    - a new Caddy version (or a missing image or platform): rebuild now
    - a pending update that fixes a CRITICAL, HIGH or unscored finding: rebuild now
    - any other pending update: wait for the weekly rebuild (WEEKLY_REBUILD_DAY, UTC)
"""

import argparse
import os
import sys
from datetime import datetime, timezone

from .config import CUSTOM_IMAGE, GHCR_IMAGE, OFFICIAL_CADDY_IMAGE, REQUIRED_PLATFORMS
from .docker_hub import check_docker_hub_tag, get_platforms_from_tag_data
from .ghcr import check_ghcr_tag
from .github_api import get_latest_caddy_release
from .http_client import TagCheckResult
from .logger import log, set_action_output
from .base_image import check_base_image_update
from .findings import load_apk_upgradable, load_findings, urgent_fixes
from .modules import check_version_updates, parse_go_replaces, save_module_versions

# Weekly rebuild for updates that aren't urgent: the daily check's run on this UTC day
# (0 = Monday ... 6 = Sunday). The check runs daily at 06:01 UTC.
WEEKLY_REBUILD_DAY = 6
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def main():
    parser = argparse.ArgumentParser(description="Check Caddy release status and module updates")
    parser.add_argument("--dry-run", action="store_true", help="Run checks without setting outputs or saving state")
    parser.add_argument("--record", action="store_true", help="Save the versions a build just used to module-versions.json")
    args = parser.parse_args()
    dry_run = args.dry_run

    if args.record:
        record_build_versions(dry_run)
        return

    start_time = datetime.now(timezone.utc)
    log.info(f"--- Starting Caddy Check at {start_time.isoformat()} ---")
    if dry_run:
        log.info("*** DRY-RUN MODE — no outputs will be set, no files written ***")

    if not REQUIRED_PLATFORMS:
        log.error("Configuration error: REQUIRED_PLATFORMS set is empty.")
        sys.exit(1)
    if not GHCR_IMAGE and not CUSTOM_IMAGE:
        log.error("Configuration error: set GITHUB_REPOSITORY, GHCR_IMAGE, or DOCKERHUB_REPOSITORY_NAME.")
        sys.exit(1)
    log.info(f"Required platforms: {REQUIRED_PLATFORMS}")
    log.info(f"GHCR image: {GHCR_IMAGE or '(not set)'}")
    log.info(f"Docker Hub image: {CUSTOM_IMAGE or '(not set)'}")

    # Get latest Caddy release
    latest_gh_tag = get_latest_caddy_release()
    docker_tag = latest_gh_tag.lstrip("v")
    log.set_summary("Caddy Release", latest_gh_tag)

    # Step 1: Check official Caddy image on Docker Hub
    log.info(f"\nStep 1: Checking official image '{OFFICIAL_CADDY_IMAGE}:{docker_tag}'...")
    official_image_ready = _check_official_image(docker_tag)

    if not official_image_ready:
        log.info("Result: Official image is not ready. No build triggered.")
        log.set_summary("Build Decision", "No — official image not ready")
        _set_outputs(needs_build=False, version=latest_gh_tag, reason="none", details="", dry_run=dry_run)
        log.print_summary()
        sys.exit(0)

    # Step 2: Check custom image on GHCR + Docker Hub
    log.info(f"\nStep 2: Checking custom image status...")
    custom_image_complete = _check_custom_image(docker_tag)

    # Step 3: Check plugin, Go and security module versions against the last build
    log.info(f"\nStep 3: Checking plugin, Go and security module versions...")
    versions = check_version_updates()
    log.set_summary("Plugin Updates", "; ".join(versions["plugin_details"]) or "None")
    log.set_summary("Go/Security Updates", "; ".join(versions["dependency_details"]) or "None")

    # Step 4: Alpine package updates and a republished official image
    log.info(f"\nStep 4: Checking Alpine packages and the official image...")
    apk = load_apk_upgradable()
    alpine_detail = None
    if apk is None:
        log.warn("  Alpine package check unavailable")
    elif apk["origins"]:
        alpine_detail = "Alpine updates: " + ", ".join(sorted(apk["origins"]))
    base_detail = check_base_image_update(docker_tag) if custom_image_complete else None
    log.set_summary("Alpine Updates", alpine_detail or ("Unknown" if apk is None else "None"))

    pending = versions["plugin_details"] + versions["dependency_details"]
    pending += [d for d in (alpine_detail, base_detail) if d]

    # Step 5: Does a pending update fix a serious finding in the published image?
    urgent, findings = [], None
    if pending and custom_image_complete and not versions["first_run"]:
        log.info(f"\nStep 5: Checking whether pending updates fix a critical, high or unscored finding...")
        findings = load_findings()
        if findings is None:
            log.warn("  Scan results unavailable; rebuilding now rather than risk delaying a fix")
        else:
            urgent = urgent_fixes(findings, versions["go_changed"], versions["changed_modules"], apk)
            log.info(f"  Urgent fixes: {', '.join(urgent) or 'none'}")
        log.set_summary("Urgent Fixes", ", ".join(urgent) or ("Unknown (no scan)" if findings is None else "None"))

    # Final decision, most significant reason first. Details list everything pending.
    weekday = datetime.now(timezone.utc).weekday()
    forced = os.environ.get("REBUILD_PENDING", "").lower() == "true"
    needs_build = True
    build_details = "; ".join(pending)
    if not custom_image_complete:
        build_reason = "new_caddy_version"
    elif versions["first_run"]:
        build_reason = "module_update"
    elif not pending:
        needs_build = False
        build_reason = "none"
    elif urgent:
        build_reason = "security_update"
        build_details = "fixes " + ", ".join(urgent) + "; " + build_details
    elif findings is None:
        build_reason = "update"
    elif forced:
        build_reason = "manual"
    elif weekday == WEEKLY_REBUILD_DAY:
        build_reason = "weekly_update"
    else:
        needs_build = False
        build_reason = "none"
        log.info(f"\n{len(pending)} pending update(s) wait for the weekly rebuild on {WEEKDAYS[WEEKLY_REBUILD_DAY]}.")
        log.set_summary("Waiting For Weekly", build_details)
        build_details = ""

    log.set_summary("Build Decision", f"{'Yes' if needs_build else 'No'} (reason: {build_reason})")
    _set_outputs(needs_build=needs_build, version=latest_gh_tag, reason=build_reason,
                 details=build_details, dry_run=dry_run)
    log.print_summary()

    end_time = datetime.now(timezone.utc)
    log.info(f"\n--- Check finished at {end_time.isoformat()} (Duration: {end_time - start_time}) ---")


def _check_official_image(docker_tag):
    """Returns True if the official Caddy image has all required platforms."""
    result, data = check_docker_hub_tag(OFFICIAL_CADDY_IMAGE, docker_tag)

    if result == TagCheckResult.FOUND:
        found = get_platforms_from_tag_data(data)
        log.info(f"  Found platforms: {found or '{}'}")
        missing = REQUIRED_PLATFORMS - found
        if not missing:
            log.info("  Official image has all required platforms.")
            log.set_summary("Official Image", "Ready (all platforms)")
            return True
        log.info(f"  Official image MISSING platforms: {missing}")
        log.set_summary("Official Image", f"Missing: {missing}")
    elif result == TagCheckResult.NOT_FOUND:
        log.info(f"  Official tag '{docker_tag}' not found.")
        log.set_summary("Official Image", "Not found")
    else:
        log.info(f"  Error checking official image: {data}")
        log.set_summary("Official Image", f"Error: {data}")

    return False


def _check_custom_image(docker_tag):
    """Returns True if the custom image exists with all platforms on GHCR or Docker Hub."""
    custom_complete = False
    ghcr_result = None

    # GHCR (primary)
    if GHCR_IMAGE:
        log.info(f"  Checking GHCR: ghcr.io/{GHCR_IMAGE}:{docker_tag}")
        ghcr_result, ghcr_data = check_ghcr_tag(GHCR_IMAGE, docker_tag)

        if ghcr_result == TagCheckResult.FOUND:
            missing = REQUIRED_PLATFORMS - ghcr_data
            if not missing:
                custom_complete = True
                log.info("  GHCR image complete.")
                log.set_summary("Custom (GHCR)", "Complete")
            else:
                log.info(f"  GHCR image missing: {missing}")
                log.set_summary("Custom (GHCR)", f"Missing: {missing}")
        elif ghcr_result == TagCheckResult.NOT_FOUND:
            log.info("  GHCR tag not found.")
            log.set_summary("Custom (GHCR)", "Not found")
        else:
            log.warn(f"  GHCR check failed: {ghcr_data}")
            log.set_summary("Custom (GHCR)", f"Error: {ghcr_data}")
    else:
        log.info("  GHCR image not configured, skipping.")
        log.set_summary("Custom (GHCR)", "Not configured")

    # Docker Hub (secondary)
    if CUSTOM_IMAGE:
        log.info(f"  Checking Docker Hub: {CUSTOM_IMAGE}:{docker_tag}")
        dh_result, dh_data = check_docker_hub_tag(CUSTOM_IMAGE, docker_tag)

        if dh_result == TagCheckResult.FOUND:
            dh_platforms = get_platforms_from_tag_data(dh_data)
            dh_missing = REQUIRED_PLATFORMS - dh_platforms
            if not dh_missing:
                log.info("  Docker Hub image complete.")
                log.set_summary("Custom (Docker Hub)", "Complete")
                # Fallback if GHCR errored
                if not custom_complete and ghcr_result == TagCheckResult.ERROR:
                    custom_complete = True
                    log.info("  Using Docker Hub as fallback (GHCR errored).")
            else:
                log.info(f"  Docker Hub image missing: {dh_missing}")
                log.set_summary("Custom (Docker Hub)", f"Missing: {dh_missing}")
        elif dh_result == TagCheckResult.NOT_FOUND:
            log.info("  Docker Hub tag not found.")
            log.set_summary("Custom (Docker Hub)", "Not found")
        else:
            log.set_summary("Custom (Docker Hub)", f"Error: {dh_data}")
    else:
        log.info("  Docker Hub image not configured, skipping.")
        log.set_summary("Custom (Docker Hub)", "Not configured")

    return custom_complete


def record_build_versions(dry_run):
    """Saves the versions a build just used. The build passes its exact Go toolchain and
    module overrides; plugin versions are looked up as the build resolved them."""
    log.info("Recording the versions this build used...")
    built_go = os.environ.get("GO_TOOLCHAIN", "")
    versions = check_version_updates(
        built_go=built_go if built_go.startswith("go") else None,
        built_security=parse_go_replaces(os.environ.get("GO_REPLACES", "")) or None,
    )
    if versions["state_changed"]:
        save_module_versions(versions["state"], dry_run)
    else:
        log.info("  Versions unchanged.")


def _set_outputs(needs_build, version, reason, details, dry_run):
    set_action_output("NEEDS_BUILD", "true" if needs_build else "false", dry_run)
    set_action_output("LATEST_VERSION", version, dry_run)
    set_action_output("BUILD_REASON", reason, dry_run)
    set_action_output("BUILD_DETAILS", details, dry_run)


if __name__ == "__main__":
    main()
