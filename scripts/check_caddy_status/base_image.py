"""Detects when the official Caddy image was republished after our last build.

Docker Official Images re-push existing tags (for example for base OS changes)
without a new Caddy release. Our image starts from the official one, so a
re-push newer than our build means the next build would differ.
"""

import json
import re
from datetime import datetime, timezone

import requests

from .config import GHCR_IMAGE, OFFICIAL_CADDY_IMAGE, REQUIRED_PLATFORMS
from .docker_hub import check_docker_hub_tag
from .http_client import TagCheckResult, request_with_retry
from .logger import log

INDEX_ACCEPT = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json"
MANIFEST_ACCEPT = "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"


def parse_timestamp(value):
    """Parses a registry timestamp (RFC 3339, 'Z' suffix, up to nanoseconds) into aware UTC, or None."""
    if not isinstance(value, str) or not value:
        return None
    value = value.strip().replace("Z", "+00:00")
    # Older Pythons need exactly 6 fractional digits; GHCR returns nanoseconds.
    value = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], value)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _official_pushed(tag):
    """Newest push time among the official tag's required platforms, or None.

    Only our platforms count: re-pushes of platforms we don't ship (Windows, s390x)
    would otherwise trigger needless rebuilds.
    """
    result, data = check_docker_hub_tag(OFFICIAL_CADDY_IMAGE, tag)
    if result != TagCheckResult.FOUND:
        return None
    pushed = []
    for img in data.get("images", []) if isinstance(data, dict) else []:
        if isinstance(img, dict) and f"{img.get('os')}/{img.get('architecture')}" in REQUIRED_PLATFORMS:
            ts = parse_timestamp(img.get("last_pushed"))
            if ts:
                pushed.append(ts)
    return max(pushed) if pushed else None


def _ghcr_created(tag):
    """When our GHCR image for this tag was built (its image config 'created'), or None.

    All platforms are built in one run, so the first linux platform is enough.
    Attestation manifests (platform 'unknown') are skipped.
    """
    if not GHCR_IMAGE:
        return None
    base = f"https://ghcr.io/v2/{GHCR_IMAGE}"
    try:
        token_resp = request_with_retry(f"https://ghcr.io/token?scope=repository:{GHCR_IMAGE}:pull", timeout=30)
        token = token_resp.json().get("token") if token_resp.status_code == 200 else None
        if not token:
            return None
        auth = {"Authorization": f"Bearer {token}"}

        index = request_with_retry(f"{base}/manifests/{tag}", headers={**auth, "Accept": INDEX_ACCEPT}, timeout=30)
        if index.status_code != 200:
            return None
        digest = next(
            (m["digest"] for m in index.json().get("manifests", []) if m.get("platform", {}).get("os") == "linux"),
            None,
        )
        if not digest:
            return None

        manifest = request_with_retry(f"{base}/manifests/{digest}", headers={**auth, "Accept": MANIFEST_ACCEPT}, timeout=30)
        if manifest.status_code != 200:
            return None
        config = request_with_retry(f"{base}/blobs/{manifest.json()['config']['digest']}", headers=auth, timeout=30)
        if config.status_code != 200:
            return None
        return parse_timestamp(config.json().get("created"))
    except (requests.exceptions.RequestException, json.JSONDecodeError, KeyError) as e:
        log.warn(f"  Could not read the build time of '{GHCR_IMAGE}:{tag}': {e}")
        return None


def check_base_image_update(tag):
    """Returns a description like 'caddy:2.11.9 republished 2026-12-12' if the official image
    is newer than our build of it, else None (also when either time is unknown)."""
    official = _official_pushed(tag)
    ours = _ghcr_created(tag)
    if official is None or ours is None:
        log.warn(f"  Could not compare base image times (official: {official}, ours: {ours}), skipping.")
        log.set_summary("Base Image", "Unknown")
        return None

    log.info(f"  Official caddy:{tag} pushed {official.isoformat()}, ours built {ours.isoformat()}")
    if official > ours:
        log.set_summary("Base Image", "Republished upstream")
        return f"caddy:{tag} republished {official.date().isoformat()}"
    log.set_summary("Base Image", "Up to date")
    return None
