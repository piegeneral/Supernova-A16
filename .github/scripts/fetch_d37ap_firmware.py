#!/usr/bin/env python3
"""Range-fetch verified iPhone 15 (D37AP) boot components from an IPSW.

The complete IPSW is never downloaded. remotezip issues HTTP byte-range requests and
reads BuildManifest.plist plus only the selected DeviceTree, kernelcache, SEP,
SPTM, TXM, and supplemental boot-chain members.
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
    # BuildManifest digest fields are binary values. Their lengths identify the
    # digest algorithm; do not assume Digest is always SHA-1 or Digest2 SHA-256.
    algorithms_by_digest_size = {
        20: "sha1",
        32: "sha256",
        48: "sha384",
        64: "sha512",
    }

    verified_digests: dict[str, dict[str, str]] = {}
    for field_name in ("Digest", "Digest2"):
        expected = digest_hex(component.get(field_name))
        if not expected:
            continue
        if len(expected) % 2:
            raise RuntimeError(
                f"{label} {field_name} is not valid even-length hexadecimal"
            )
        digest_size = len(expected) // 2
        algorithm = algorithms_by_digest_size.get(digest_size)
        if algorithm is None:
            raise RuntimeError(
                f"{label} has unsupported {field_name} length: "
                f"{digest_size} bytes ({len(expected)} hex characters)"
            )

        calculated = hashlib.new(algorithm, data).hexdigest()
        if calculated != expected:
            raise RuntimeError(
                f"{label} {field_name} mismatch using {algorithm}: "
                f"calculated={calculated}, manifest={expected}, "
                f"bytes={len(data)}, digest_bytes={digest_size}, "
                f"component_info={json.dumps(component.get('Info', {}), sort_keys=True, default=str)}"
            )
        verified_digests[field_name] = {
            "algorithm": algorithm,
            "value": calculated,
        }

    if not verified_digests:
        raise RuntimeError(
            f"{label} has no supported manifest Digest or Digest2 to verify"
        )

    return {
        "size": len(data),
        "sha1": hashlib.sha1(data).hexdigest(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "manifest_digests_verified": verified_digests,
        "manifest_digest_verified": True,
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
        names = set(archive.namelist())

        # A restore manifest can contain multiple BuildIdentities for the same
        # board (for example, different restore behaviors). Do not assume that
        # DeviceClass uniquely identifies one entry. Keep only identities for
        # this exact product that expose both required components in the IPSW.
        candidates: list[tuple[int, dict[str, Any], str, dict[str, Any], str, dict[str, Any]]] = []
        rejected: list[str] = []
        for index, candidate in enumerate(identities):
            info = candidate.get("Info", {})
            device_class = str(info.get("DeviceClass", "")).upper()
            product_type = info.get("ProductType")
            if device_class != BOARD_CONFIG:
                continue
            if product_type and product_type != PRODUCT_TYPE:
                rejected.append(
                    f"identity[{index}] product mismatch: {product_type!r}"
                )
                continue
            try:
                candidate_dt_path, candidate_dt_component = component_path(candidate, "DeviceTree")
                candidate_kc_path, candidate_kc_component = component_path(candidate, "KernelCache")
            except RuntimeError as error:
                rejected.append(f"identity[{index}]: {error}")
                continue
            missing = [
                path for path in (candidate_dt_path, candidate_kc_path)
                if path not in names
            ]
            if missing:
                rejected.append(f"identity[{index}] missing IPSW members: {missing}")
                continue
            candidates.append((
                index, candidate, candidate_dt_path, candidate_dt_component,
                candidate_kc_path, candidate_kc_component
            ))

        if not candidates:
            found = sorted({
                str(identity.get("Info", {}).get("DeviceClass", ""))
                for identity in identities
            })
            raise RuntimeError(
                f"No usable {BOARD_CONFIG}/{PRODUCT_TYPE} BuildIdentity contains "
                f"both DeviceTree and KernelCache. DeviceClass values: {found}. "
                f"Rejected candidates: {rejected}"
            )

        # Collapse entries only when both component paths and their manifest
        # digests are identical. If they differ, stop and print their metadata
        # rather than silently selecting an unverified restore variant.
        def component_signature(path: str, component: dict[str, Any]) -> tuple[str, str | None, str | None]:
            return (
                path,
                digest_hex(component.get("Digest")),
                digest_hex(component.get("Digest2")),
            )

        signatures: dict[tuple[Any, ...], list[tuple[int, dict[str, Any], str, dict[str, Any], str, dict[str, Any]]]] = {}
        for candidate in candidates:
            index, identity, candidate_dt_path, candidate_dt_component, candidate_kc_path, candidate_kc_component = candidate
            signature = (
                component_signature(candidate_dt_path, candidate_dt_component),
                component_signature(candidate_kc_path, candidate_kc_component),
            )
            signatures.setdefault(signature, []).append(candidate)

        if len(signatures) != 1:
            details = []
            for index, identity, candidate_dt_path, candidate_dt_component, candidate_kc_path, candidate_kc_component in candidates:
                info = identity.get("Info", {})
                details.append({
                    "identity_index": index,
                    "product_type": info.get("ProductType"),
                    "device_class": info.get("DeviceClass"),
                    "variant": info.get("Variant"),
                    "restore_behavior": info.get("RestoreBehavior"),
                    "device_tree_path": candidate_dt_path,
                    "kernelcache_path": candidate_kc_path,
                })
            raise RuntimeError(
                "Multiple non-equivalent D37AP BuildIdentities contain the required "
                "components; refusing to guess which restore variant to use. "
                f"Candidates: {json.dumps(details, sort_keys=True)}"
            )

        equivalent_candidates = next(iter(signatures.values()))
        selected = equivalent_candidates[0]
        identity_index, identity, dt_path, dt_component, kc_path, kc_component = selected

        # Inventory secure-boot-related components from the exact selected
        # BuildIdentity. Do not assume component names or download arbitrary
        # firmware members; record only entries actually present in this IPSW.
        secure_component_inventory = []
        for component_name, component_data in identity.get("Manifest", {}).items():
            searchable = component_name.lower()
            component_path_value = component_data.get("Info", {}).get("Path")
            if any(token in searchable for token in ("sptm", "txm", "trustedexecution", "securepagetable", "trustcache", "roothash", "sep")):
                secure_component_inventory.append({
                    "component_name": component_name,
                    "ipsw_path": component_path_value,
                    "archive_member_present": bool(component_path_value and component_path_value in names),
                    "digest": digest_hex(component_data.get("Digest")),
                    "digest2": digest_hex(component_data.get("Digest2")),
                })
        secure_component_inventory.sort(key=lambda item: item["component_name"])
        print(
            f"Selected BuildIdentity index {identity_index}; "
            f"{len(equivalent_candidates)} equivalent D37AP identities share "
            "the same DeviceTree and KernelCache paths/digests."
        )

        # Read only the selected ZIP members. Neither the full IPSW nor any
        # unselected archive content is downloaded or persisted.
        device_tree = archive.read(dt_path)
        kernelcache = archive.read(kc_path)

        # Preserve the exact boot-chain monitor images required by this kernel.
        # The regular and restore variants are distinct manifest components;
        # retain both so the emulator can be tested against the correct payload.
        boot_chain_specs = (
            ("SEP", "d37ap-seprom.im4p"),
            ("Ap,SecurePageTableMonitor", "d37ap-sptm.im4p"),
            ("Ap,TrustedExecutionMonitor", "d37ap-txm.im4p"),
            ("Ap,RestoreSecurePageTableMonitor", "d37ap-restore-sptm.im4p"),
            ("Ap,RestoreTrustedExecutionMonitor", "d37ap-restore-txm.im4p"),
        )
        boot_chain_data: list[dict[str, Any]] = []
        boot_chain_warnings: list[dict[str, str]] = []
        optional_restore_components = {
            "Ap,RestoreSecurePageTableMonitor",
            "Ap,RestoreTrustedExecutionMonitor",
        }
        for component_name, artifact_name in boot_chain_specs:
            component_path_value, component = component_path(identity, component_name)
            if component_path_value not in names:
                raise RuntimeError(
                    f"{component_name} IPSW member is missing: {component_path_value}"
                )
            payload = archive.read(component_path_value)
            try:
                hashes = hash_and_verify(payload, component, component_name)
            except RuntimeError as error:
                # Restore-only firmware is not used by the normal iOS boot
                # path. Keep its manifest inventory and the exact verification
                # failure, but do not let it block the verified regular SPTM
                # and TXM images required by the kernel boot probe.
                if component_name not in optional_restore_components:
                    raise
                warning = {
                    "component_name": component_name,
                    "ipsw_path": component_path_value,
                    "verification_status": "failed_optional_restore_component",
                    "error": str(error),
                }
                boot_chain_warnings.append(warning)
                print(f"WARNING: optional restore firmware was not accepted: {warning}")
                continue
            boot_chain_data.append({
                "component_name": component_name,
                "ipsw_path": component_path_value,
                "artifact": artifact_name,
                "data": payload,
                **hashes,
            })

        # iBoot is useful for investigating the runtime DRAM setup and the
        # DeviceTree handoff. Keep every iBoot-named component actually present
        # in this exact BuildIdentity, rather than guessing a filename.
        iboot_index = 0
        for component_name, component in identity.get("Manifest", {}).items():
            if "iboot" not in component_name.lower():
                continue
            component_path_value = component.get("Info", {}).get("Path")
            if not component_path_value or component_path_value not in names:
                continue
            payload = archive.read(component_path_value)
            try:
                hashes = hash_and_verify(payload, component, component_name)
            except RuntimeError as error:
                # iBoot is retained only for supplemental memory-handoff
                # research. A personalization/digest mismatch must be visible,
                # but must not weaken verification of the required boot inputs.
                warning = {
                    "component_name": component_name,
                    "ipsw_path": component_path_value,
                    "verification_status": "failed_optional_iboot_component",
                    "error": str(error),
                }
                boot_chain_warnings.append(warning)
                print(f"WARNING: optional iBoot analysis input was not accepted: {warning}")
                continue
            boot_chain_data.append({
                "component_name": component_name,
                "ipsw_path": component_path_value,
                "artifact": f"d37ap-iboot-{iboot_index}.im4p",
                "data": payload,
                **hashes,
            })
            iboot_index += 1

    dt_hashes = hash_and_verify(device_tree, dt_component, "DeviceTree")
    kc_hashes = hash_and_verify(kernelcache, kc_component, "KernelCache")

    with tempfile.TemporaryDirectory(prefix="supernova-a16-d37ap-") as temp_dir:
        dt_file = Path(temp_dir) / Path(dt_path).name
        dt_file.write_bytes(device_tree)

        parsed = subprocess.run(
            ["ipsw", "dtree", str(dt_file), "--json"],
            check=True,
            capture_output=True,
            text=True,
        )
        tree_json = json.loads(parsed.stdout)

        artifacts = Path("artifacts")
        artifacts.mkdir(exist_ok=True)

        # Keep the DeviceTree's memory declaration separate from the JSON
        # parser's generic node inventory. The root declares two address cells
        # and two size cells, so a conventional memory "reg" needs four
        # 32-bit cells (16 bytes). ipsw currently decodes this D37AP node's
        # four-byte zero value as integer 0; that is not a usable base/size
        # tuple and must never be treated as physical RAM at address zero.
        root = tree_json.get("device-tree", {})
        root_address_cells = root.get("#address-cells")
        root_size_cells = root.get("#size-cells")
        memory_nodes: list[dict[str, Any]] = []

        def collect_memory_nodes(node: Any, path: str = "") -> None:
            if isinstance(node, dict):
                for node_name, node_value in node.items():
                    if not isinstance(node_value, dict):
                        continue
                    node_path = f"{path}/{node_name}"
                    if node_value.get("device_type") == "memory":
                        reg = node_value.get("reg")
                        valid_tuple = (
                            isinstance(reg, list)
                            and isinstance(root_address_cells, int)
                            and isinstance(root_size_cells, int)
                            and len(reg) == root_address_cells + root_size_cells
                        )
                        memory_nodes.append({
                            "path": node_path,
                            "device_type": "memory",
                            "reg_parsed": reg,
                            "root_address_cells": root_address_cells,
                            "root_size_cells": root_size_cells,
                            "status": (
                                "decoded_standard_reg"
                                if valid_tuple
                                else "unresolved_nonstandard_or_missing_reg"
                            ),
                            "usable_base": None,
                            "usable_size": None,
                            "note": (
                                "A standard reg tuple is present; decode its cells "
                                "according to the parent bus before using it."
                                if valid_tuple
                                else "The parsed reg is not a complete address/size cell "
                                "tuple. Do not infer DRAM base or size from this node."
                            ),
                        })
                    collect_memory_nodes(node_value, node_path)
            elif isinstance(node, list):
                for index, child in enumerate(node):
                    collect_memory_nodes(child, f"{path}[{index}]")

        collect_memory_nodes(root, "")
        memory_audit = {
            "device": PRODUCT_TYPE,
            "board_config": BOARD_CONFIG,
            "root_address_cells": root_address_cells,
            "root_size_cells": root_size_cells,
            "memory_nodes": memory_nodes,
            "dram_layout_status": (
                "resolved"
                if memory_nodes and all(
                    item["status"] == "decoded_standard_reg"
                    for item in memory_nodes
                )
                else "unresolved_no_safe_dram_change"
            ),
            "policy": "Never substitute a guessed DRAM base or size for an invalid DeviceTree reg property.",
        }
        (artifacts / "d37ap-memory-map.json").write_text(
            json.dumps(memory_audit, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        # Preserve the exact manifest-verified IPSW members for subsequent
        # hardware and kernel analysis. These are not modified or re-encoded.
        (artifacts / "d37ap-devicetree.im4p").write_bytes(device_tree)
        (artifacts / "d37ap-kernelcache.release.iphone15b").write_bytes(kernelcache)
        (artifacts / "d37ap-devicetree.json").write_text(
            json.dumps(tree_json, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    artifacts = Path("artifacts")
    artifacts.mkdir(exist_ok=True)
    boot_chain_report = []
    for item in boot_chain_data:
        (artifacts / item["artifact"]).write_bytes(item["data"])
        boot_chain_report.append({
            key: value for key, value in item.items() if key != "data"
        })

    # The T8120 machine's sep-rom property expects the decompressed SEP payload,
    # not the surrounding IM4P container. Verify the container against the
    # BuildManifest above, then extract its payload with the pinned ipsw parser.
    seprom_payload = artifacts / "d37ap-seprom.bin"
    subprocess.run(
        [
            "ipsw", "img4", "im4p", "extract",
            str(artifacts / "d37ap-seprom.im4p"),
            "--output", str(seprom_payload),
        ],
        check=True,
    )
    if not seprom_payload.is_file() or seprom_payload.stat().st_size == 0:
        raise RuntimeError("SEP ROM payload extraction produced no data")
    seprom_payload_report = {
        "artifact": seprom_payload.name,
        "size": seprom_payload.stat().st_size,
        "sha256": hashlib.sha256(seprom_payload.read_bytes()).hexdigest(),
        "derived_from_manifest_verified_component": "SEP",
    }

    report = {
        "device": PRODUCT_TYPE,
        "board_config": BOARD_CONFIG,
        "soc": "T8120 / Apple A16",
        "ios_version": firmware.get("version"),
        "build": firmware.get("buildid"),
        "firmware_url": url,
        "device_tree": {"ipsw_path": dt_path, **dt_hashes},
        "kernelcache": {
            "ipsw_path": kc_path,
            "artifact": "d37ap-kernelcache.release.iphone15b",
            **kc_hashes,
        },
        "secure_boot_component_inventory": secure_component_inventory,
        "boot_chain_components": boot_chain_report,
        "sep_rom_payload": seprom_payload_report,
        "boot_chain_verification_warnings": boot_chain_warnings,
        "selected_build_identity": {
            "index": identity_index,
            "product_type": identity.get("Info", {}).get("ProductType"),
            "device_class": identity.get("Info", {}).get("DeviceClass"),
            "variant": identity.get("Info", {}).get("Variant"),
            "restore_behavior": identity.get("Info", {}).get("RestoreBehavior"),
        },
        "device_tree_artifact": "d37ap-devicetree.im4p",
        "memory_map_artifact": "d37ap-memory-map.json",
        "full_ipsw_downloaded": False,
        "component_binaries_persisted": True,
    }
    (Path("artifacts") / "d37ap-firmware-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(report, indent=2, sort_keys=True))
    print("Parsed DeviceTree JSON: artifacts/d37ap-devicetree.json")
    print("Verified DeviceTree and kernelcache binaries are retained in the workflow artifact.")


if __name__ == "__main__":
    main()
