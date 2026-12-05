#!/usr/bin/env python3
"""Extract RAM/boot-argument clues from the genuine D37AP kernelcache.

This is evidence collection only: strings and symbol names are not physical
addresses, and this script never assigns a DRAM base or size.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

KERNEL = Path("artifacts/d37ap-kernelcache.release.iphone15b.decompressed")
SYMBOLS = Path("artifacts/d37ap-kernel-memory-symbols.txt")
OUT = Path("artifacts/d37ap-kernel-ram-clues.json")

TERMS = re.compile(
    r"(?i)(gphys|physbase|physsize|phys.?mem|mem.?size|memory.?map|"
    r"boot.?args|bootargs|dram|ram.?base|ram.?size|vm.?base|"
    r"mem.?region|memory.?region|device.?tree)"
)
PRINTABLE = re.compile(rb"[ -~]{5,}")

def main() -> None:
    if not KERNEL.is_file():
        raise SystemExit(f"Missing decompressed kernelcache: {KERNEL}")

    data = KERNEL.read_bytes()
    strings = []
    for match in PRINTABLE.finditer(data):
        raw = match.group()
        value = raw.decode("ascii", errors="replace")
        if TERMS.search(value):
            strings.append({
                "offset_hex": hex(match.start()),
                "text": value[:500],
            })

    symbols = []
    if SYMBOLS.is_file():
        for line in SYMBOLS.read_text(encoding="utf-8", errors="replace").splitlines():
            if TERMS.search(line):
                symbols.append(line[:1000])

    report = {
        "device": "iPhone15,4",
        "board": "D37AP",
        "kernelcache_bytes": len(data),
        "matching_kernel_strings": strings,
        "matching_kernel_symbols": symbols,
        "ram_base": None,
        "ram_size": None,
        "status": "clues_collected_no_physical_range_proven",
        "warning": (
            "Kernel strings and symbol names identify investigation leads only. "
            "They do not establish runtime values or a physical DRAM range. "
            "Do not change DRAM_BASE from this report alone."
        ),
    }
    OUT.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "kernelcache_bytes": len(data),
        "matching_kernel_strings": len(strings),
        "matching_kernel_symbols": len(symbols),
        "output": str(OUT),
        "status": report["status"],
    }, indent=2))

if __name__ == "__main__":
    main()
