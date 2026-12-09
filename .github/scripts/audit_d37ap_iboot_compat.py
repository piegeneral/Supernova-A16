#!/usr/bin/env python3
"""Compare genuine D37AP DeviceTree compatibles with the simulated iBoot whitelist.

This is a diagnostic only. It does not change the whitelist or claim that a
missing compatible is safe to support.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

TREE = Path("artifacts/d37ap-devicetree.json")
IBOOT = Path("hw/arm/iboot/iboot.c")
OUT = Path("artifacts/d37ap-iboot-compatible-audit.json")
REQUIRED_D37AP_COMPATIBLES = {"arm-io,t8120", "aic,2"}


def children(node: dict[str, Any]):
    for item in node.get("children", []):
        if isinstance(item, dict) and len(item) == 1:
            name, child = next(iter(item.items()))
            if isinstance(child, dict):
                yield name, child


def walk(node: dict[str, Any], path: str = ""):
    yield path or "/", node
    for name, child in children(node):
        yield from walk(child, f"{path}/{name}")


def compatible_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [part for part in value.split("\0") if part]
    if isinstance(value, list):
        return [str(part) for part in value if part]
    return []


def main() -> None:
    tree = json.loads(TREE.read_text(encoding="utf-8"))["device-tree"]
    source = IBOOT.read_text(encoding="utf-8")
    match = re.search(r"static const char\* KEEP_COMP\[\]\s*=\s*\{(.*?)\n\};", source, re.S)
    if not match:
        raise SystemExit("Could not locate KEEP_COMP in hw/arm/iboot/iboot.c")

    # The C whitelist stores NUL-separated compatible alternatives, terminated
    # by '$'. Match its prefix behavior without treating comments as entries.
    literals = re.findall(r'"((?:\\.|[^"\\])*)"', match.group(1))
    whitelist: set[str] = set()
    for literal in literals:
        decoded = bytes(literal, "utf-8").decode("unicode_escape")
        whitelist.update(part for part in decoded.split("\0") if part and part != "$")

    occurrences: dict[str, list[str]] = defaultdict(list)
    for path, node in walk(tree):
        for value in compatible_values(node.get("compatible")):
            occurrences[value].append(path)

    supported = []
    missing = []
    for value, paths in sorted(occurrences.items()):
        # apple_iboot_process_dt_node accepts a property if any whitelist
        # entry matches the beginning of the property bytes.
        accepted_by = next((entry for entry in whitelist if value.startswith(entry)), None)
        item = {"compatible": value, "node_count": len(paths), "example_paths": paths[:8]}
        if accepted_by:
            item["matched_whitelist_entry"] = accepted_by
            supported.append(item)
        else:
            missing.append(item)

    required_missing = sorted(REQUIRED_D37AP_COMPATIBLES - {item["compatible"] for item in supported})
    report = {
        "device": "iPhone15,4",
        "board": "D37AP",
        "whitelist_source": "hw/arm/iboot/iboot.c: KEEP_COMP",
        "unique_compatible_count": len(occurrences),
        "matched_compatible_count": len(supported),
        "unmatched_compatible_count": len(missing),
        "matched": supported,
        "unmatched": missing,
        "required_d37ap_compatibles": sorted(REQUIRED_D37AP_COMPATIBLES),
        "required_d37ap_compatibles_missing": required_missing,
        "status": "failed_required_d37ap_nodes_not_preserved" if required_missing else "passed_required_d37ap_nodes_preserved_with_other_compatibles_diagnostic_only",
        "warning": (
            "An unmatched compatible is a candidate for review, not proof that "
            "the corresponding device is required or implemented. Do not add "
            "entries without confirming the device model and its dependencies."
        ),
    }
    OUT.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if required_missing:
        raise SystemExit("D37AP iBoot whitelist drops required parent/controller compatibles: " + ", ".join(required_missing))
    print(json.dumps({
        "unique_compatible_count": report["unique_compatible_count"],
        "matched_compatible_count": report["matched_compatible_count"],
        "unmatched_compatible_count": report["unmatched_compatible_count"],
        "output": str(OUT),
        "required_d37ap_compatibles_missing": required_missing,
        "status": report["status"],
    }, indent=2))


if __name__ == "__main__":
    main()
