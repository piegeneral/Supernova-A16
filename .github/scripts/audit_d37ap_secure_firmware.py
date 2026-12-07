#!/usr/bin/env python3
"""Audit whether the D37AP kernel's secure-boot firmware prerequisites are staged.

This is deliberately an inventory check, not a firmware extractor or emulator
patch. iBoot reads SPTM/TXM from the mounted Preboot/FUD filesystem paths.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ARTIFACTS = Path("artifacts")
REPORT = ARTIFACTS / "d37ap-firmware-report.json"
MACHO = ARTIFACTS / "d37ap-kernel-macho-info.json"
OUTPUT = ARTIFACTS / "d37ap-secure-firmware-audit.json"


def strings_in(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield str(key)
            yield from strings_in(child)
    elif isinstance(value, list):
        for child in value:
            yield from strings_in(child)


def main() -> None:
    if not REPORT.is_file():
        raise SystemExit(f"Missing required firmware report: {REPORT}")

    report = json.loads(REPORT.read_text(encoding="utf-8"))
    inventory = report.get("secure_boot_component_inventory", [])

    macho_available = MACHO.is_file()
    segment_names: list[str] = []
    if macho_available:
        macho = json.loads(MACHO.read_text(encoding="utf-8"))
        segment_names = sorted({
            value for value in strings_in(macho)
            if value in {"__DATA_SPTM", "__TEXT", "__DATA"}
        })

    has_sptm_segment = "__DATA_SPTM" in segment_names
    boot_chain = report.get("boot_chain_components", [])
    normalized_inventory = []
    for item in inventory:
        name = str(item.get("component_name", ""))
        path = str(item.get("ipsw_path") or "")
        label = (name + " " + path).lower()
        if any(token in label for token in ("sptm", "securepagetable", "txm", "trustedexecution")):
            normalized_inventory.append(item)

    sptm_candidates = [
        item for item in normalized_inventory
        if any(token in (str(item.get("component_name", "")) + " " + str(item.get("ipsw_path", ""))).lower()
               for token in ("sptm", "securepagetable"))
        and item.get("archive_member_present")
    ]
    txm_candidates = [
        item for item in normalized_inventory
        if any(token in (str(item.get("component_name", "")) + " " + str(item.get("ipsw_path", ""))).lower()
               for token in ("txm", "trustedexecution"))
        and item.get("archive_member_present")
    ]

    def verified_artifact(component_name: str) -> dict[str, Any] | None:
        for item in boot_chain:
            if item.get("component_name") == component_name:
                artifact = ARTIFACTS / str(item.get("artifact", ""))
                if (
                    item.get("manifest_digest_verified") is True
                    and artifact.is_file()
                ):
                    return item
        return None

    verified_sptm = verified_artifact("Ap,SecurePageTableMonitor")
    verified_txm = verified_artifact("Ap,TrustedExecutionMonitor")
    verified_iboot = [
        item for item in boot_chain
        if "iboot" in str(item.get("component_name", "")).lower()
        and item.get("manifest_digest_verified") is True
        and (ARTIFACTS / str(item.get("artifact", ""))).is_file()
    ]

    if not macho_available:
        status = "kernel_macho_report_missing"
    elif has_sptm_segment and not (sptm_candidates and txm_candidates):
        status = "sptm_txm_required_but_not_in_manifest"
    elif has_sptm_segment and not (verified_sptm and verified_txm):
        status = "sptm_txm_manifest_candidates_found_but_artifacts_not_verified"
    elif has_sptm_segment:
        status = "sptm_txm_manifest_verified_artifacts_available_not_boot_tested"
    else:
        status = "no_sptm_segment_detected_in_macho_report"

    result = {
        "device": report.get("device"),
        "ios_version": report.get("ios_version"),
        "build": report.get("build"),
        "kernel_macho_report_available": macho_available,
        "kernel_has_DATA_SPTM_segment": has_sptm_segment if macho_available else None,
        "secure_firmware_manifest_candidates": normalized_inventory,
        "sptm_candidate_members_present": sptm_candidates,
        "txm_candidate_members_present": txm_candidates,
        "verified_sptm_artifact": verified_sptm,
        "verified_txm_artifact": verified_txm,
        "verified_iboot_artifacts": verified_iboot,
        "boot_chain_component_artifacts": boot_chain,
        "required_iboot_preboot_paths": {
            "sptm": "usr/standalone/firmware/FUD/Ap,SecurePageTableMonitor.img4",
            "txm": "usr/standalone/firmware/FUD/Ap,TrustedExecutionMonitor.img4",
        },
        "status": status,
        "important_limit": (
            "The workflow now retains manifest-digest-verified raw iBoot, SPTM, and "
            "TXM component files when present. T8120 exposes direct sptm= and txm= "
            "file inputs to the emulator's iBoot loader, avoiding a Preboot filesystem "
            "for these two images. This does not prove that the IMG4 payloads load "
            "successfully or that XNU boots; a real kernel boot and UART output remain "
            "unverified."
        ),
    }
    OUTPUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
