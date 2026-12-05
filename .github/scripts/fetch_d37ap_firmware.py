#!/usr/bin/env python3
"""Range-fetch only the iPhone 15 (D37AP) DeviceTree and kernelcache from an IPSW.

The complete IPSW is never downloaded. remotezip issues HTTP byte-range requests and
reads only BuildManifest.plist plus the two selected firmware members.
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from remotezip import RemoteZip

PRODUCT_TYPE = "iPhone15,4"
BOARD_CONFIG = "D37AP"
FIRMWARE_API = f"https://api.ipsw.me/v4/device/{PRODUCT_TYPE}?type=ipsw"


def get_latest_signed_firmware() -> dict[str, Any]:
    request = urllib.request.Request(
        FIRMWARE_API,
        headers={"User-Agent": "Supernova-A16-D37AP-inspector/1.0"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)

    firmwares = payload.get("firmwares", [])
    signed = [item for item in firmwares if item.get("signed") is True]
    if not signed:
        raise RuntimeError(f"No signed IPSW listed for {PRODUCT_TYPE}")

    signed.sort(key=lambda item: item.get("releasedate", ""), reverse=True)
    firmware = signed[0]
    url = firmware.get("url", "")
    if not url.startswith("https://"):
        raise RuntimeError("Firmware API did not return an HTTPS IPSW URL")
    return firmware


def component_path(identity: dict[str, Any], component_name: str) -> tuple[str, dict[str, Any]]:
    manifest = identity.get("Manifest", {})
    component = manifest.get(component_name)
    if not isinstance(component, dict):
        raise RuntimeError(f"BuildIdentity has no {component_name} component")
    path = component.get("Info", {}).get("Path")
    if not path:
        raise RuntimeError(f"{component_name} has no Info.Path")
    return path, component


def digest_hex(value: Any) -> str | None:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, str):
        return value.lower()
    return None


def hash_and_verify(data: bytes, component: dict[str, Any], label: str) -> dict[str, Any]:
    sha1 = hashlib.sha1(data).hexdigest()
    sha256 = hashlib.sha256(data).hexdigest()
    expected_sha1 = digest_hex(component.get("Digest"))
    expected_sha256 = digest_hex(component.get("Digest2"))

    if expected_sha1 and sha1 != expected_sha1:
        raise RuntimeError(f"{label} SHA-1 does not match BuildManifest.plist")
    if expected_sha256 and sha256 != expected_sha256:
        raise RuntimeError(f"{label} SHA-256 does not match BuildManifest.plist")

    return {
        "size": len(data),
        "sha1": sha1,
        "sha256": sha256,
        "manifest_sha1": expected_sha1,
        "manifest_sha256": expected_sha256,
        "manifest_digest_verified": bool(
            (expected_sha1 and sha1 == expected_sha1)
            or (expected_sha256 and sha256 == expected_sha256)
        ),
    }


def main() -> None:
    firmware = get_latest_signed_firmware()
    url = firmware["url"]
    print(
        f"Firmware: iOS {firmware.get('version')} "
        f"({firmware.get('buildid')}) for {PRODUCT_TYPE}"
    )
    print(f"Board target: {BOARD_CONFIG}")
    print(f"IPSW URL: {url}")
    print("Opening IPSW with remotezip; the full archive will not be downloaded.")

    with RemoteZip(url, timeout=(30, 180)) as archive:
        manifest_bytes = archive.read("BuildManifest.plist")
        build_manifest = plistlib.loads(manifest_bytes)

        identities = build_manifest.get("BuildIdentities", [])
        matches = [
            identity
            for identity in identities
            if str(identity.get("Info", {}).get("DeviceClass", "")).upper() == BOARD_CONFIG
        ]
        if len(matches) != 1:
            found = sorted(
                {
                    str(identity.get("Info", {}).get("DeviceClass", ""))
                    for identity in identities
                }
            )
            raise RuntimeError(
                f"Expected exactly one {BOARD_CONFIG} BuildIdentity; found {len(matches)}. "
                f"DeviceClass values: {found}"
            )

        identity = matches[0]
        product = identity.get("Info", {}).get("ProductType")
        if product and product != PRODUCT_TYPE:
            raise RuntimeError(f"BuildIdentity product mismatch: {product}")

        dt_path, dt_component = component_path(identity, "DeviceTree")
        kc_path, kc_component = component_path(identity, "KernelCache")

        names = set(archive.namelist())
        for path in (dt_path, kc_path):
            if path not in names:
                raise RuntimeError(f"BuildManifest component is missing from IPSW: {path}")

        # Read only these two ZIP members. Neither the full IPSW nor either member
        # is persisted in the repository or uploaded as a binary artifact.
        device_tree = archive.read(dt_path)
        kernelcache = archive.read(kc_path)

    dt_hashes = hash_and_verify(device_tree, dt_component, "DeviceTree")
    kc_hashes = hash_and_verify(kernelcache, kc_component, "KernelCache")

    with tempfile.TemporaryDirectory(prefix="supernova-a16-d37ap-") as temp_dir:
        dt_file = Path(temp_dir) / Path(dt_path).name
        dt_file.write_bytes(device_tree)

        parsed = subprocess.run(
            ["ipsw", "dtree", str(dt_file), "--json", "--no-color"],
            check=True,
            capture_output=True,
            text=True,
        )
        tree_json = json.loads(parsed.stdout)

        artifacts = Path("artifacts")
        artifacts.mkdir(exist_ok=True)
        (artifacts / "d37ap-devicetree.json").write_text(
            json.dumps(tree_json, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    report = {
        "device": PRODUCT_TYPE,
        "board_config": BOARD_CONFIG,
        "soc": "T8120 / Apple A16",
        "ios_version": firmware.get("version"),
        "build": firmware.get("buildid"),
        "firmware_url": url,
        "device_tree": {"ipsw_path": dt_path, **dt_hashes},
        "kernelcache": {"ipsw_path": kc_path, **kc_hashes},
        "full_ipsw_downloaded": False,
        "component_binaries_persisted": False,
    }
    (Path("artifacts") / "d37ap-firmware-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(report, indent=2, sort_keys=True))
    print("Parsed DeviceTree JSON: artifacts/d37ap-devicetree.json")
    print("Temporary component bytes were removed when the job exited.")


if __name__ == "__main__":
    main()
