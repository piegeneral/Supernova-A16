#!/usr/bin/env python3
"""Collect evidence for the D37AP physical RAM layout without guessing addresses."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

TREE = Path("artifacts/d37ap-devicetree.json")
SYMBOLS = Path("artifacts/d37ap-kernel-memory-symbols.txt")
IBOOT_STRINGS = Path("artifacts/d37ap-iboot-strings.txt")
OUT = Path("artifacts/d37ap-memory-investigation.json")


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


def main() -> None:
    tree = json.loads(TREE.read_text(encoding="utf-8"))["device-tree"]
    nodes = []
    for path, node in walk(tree):
        interesting = (
            path in ("/memory", "/pram", "/vram", "/chosen/memory-map",
                     "/chosen/carveout-memory-map", "/chosen/memory-report")
            or any(token in key.lower() for key in node
                   for token in ("memory", "dram", "carveout", "phys"))
        )
        if not interesting:
            continue
        props = {key: value for key, value in node.items() if key != "children"}
        nodes.append({"path": path, "properties": props})

    symbol_lines = []
    if SYMBOLS.exists():
        for line in SYMBOLS.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.search(r"(?i)(phys|mem|dram|ram|boot.?arg|page.?size|vm.?base)", line):
                symbol_lines.append(line)

    iboot_lines = []
    if IBOOT_STRINGS.is_file():
        for line in IBOOT_STRINGS.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.search(r"(?i)(dram|memsize|memory.?map|phys.?mem|boot.?args|bootargs)", line):
                iboot_lines.append(line[:1000])

    report = {
        "device": "iPhone15,4",
        "board": "D37AP",
        "root_address_cells": tree.get("#address-cells"),
        "root_size_cells": tree.get("#size-cells"),
        "device_tree_memory_evidence": nodes,
        "kernel_memory_symbol_evidence": symbol_lines,
        "iboot_memory_string_evidence": iboot_lines,
        "iboot_strings_available": IBOOT_STRINGS.is_file(),
        "ram_base": None,
        "ram_size": None,
        "status": "unresolved_requires_raw_property_or_bootloader_evidence",
        "interpretation": (
            "The parsed /memory reg property is not a usable address/size tuple. "
            "Do not infer the RAM base from hw/arm/t8120.c or the smoke-test RAM "
            "size. Use the preserved raw DeviceTree/IM4P and kernel or iBoot "
            "memory-map evidence to establish the physical range."
        ),
    }
    OUT.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
