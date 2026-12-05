#!/usr/bin/env python3
"""Validate key D37AP DeviceTree facts against the T8120 emulator setup."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def named_children(node: dict):
    for item in node.get("children", []):
        if isinstance(item, dict) and len(item) == 1:
            name, value = next(iter(item.items()))
            if isinstance(value, dict):
                yield name, value


def find_node(root: dict, path: str) -> dict:
    node = root
    for part in path.strip("/").split("/"):
        try:
            node = next(value for name, value in named_children(node) if name == part)
        except StopIteration as exc:
            raise RuntimeError(f"DeviceTree node not found: /{path}") from exc
    return node


def walk(node: dict, path: str = ""):
    yield path or "/", node
    for name, child in named_children(node):
        yield from walk(child, f"{path}/{name}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: audit_d37ap_devtree.py artifacts/d37ap-devicetree.json")
    tree = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["device-tree"]
    source = Path("hw/arm/t8120.c").read_text(encoding="utf-8")

    cpus_node = find_node(tree, "/cpus")
    cpus = []
    for name, node in named_children(cpus_node):
        if node.get("device_type") == "cpu":
            cpus.append({
                "node": name,
                "compatible": node.get("compatible"),
                "reg": node.get("reg"),
                "cluster_id": node.get("cluster-id"),
                "cluster_type": node.get("cluster-type"),
            })
    cpus.sort(key=lambda item: item["reg"] if isinstance(item["reg"], int) else -1)
    expected_regs = [0, 1, 2, 3, 256, 257]
    if [cpu["reg"] for cpu in cpus] != expected_regs:
        raise RuntimeError(f"Unexpected D37AP CPU MPIDR list: {[cpu['reg'] for cpu in cpus]}")
    if [cpu["cluster_type"] for cpu in cpus] != ["E", "E", "E", "E", "P", "P"]:
        raise RuntimeError("D37AP CPU cluster topology differs from expected 4E+2P")

    aic = find_node(tree, "/arm-io/aic")
    aic_phandle = aic.get("AAPL,phandle")
    if aic.get("compatible") != "aic,2" or aic.get("#main-cpus") != 6:
        raise RuntimeError("Unexpected D37AP AIC compatible or main CPU count")
    aic_interrupts = []
    for path, node in walk(tree):
        if node.get("interrupt-parent") == [aic_phandle]:
            values = node.get("interrupts", [])
            if isinstance(values, int):
                values = [values]
            if isinstance(values, list):
                for value in values:
                    if isinstance(value, int):
                        aic_interrupts.append((value, path))
    if not aic_interrupts:
        raise RuntimeError("No interrupt IDs reference the D37AP AIC")
    max_irq, max_irq_path = max(aic_interrupts, key=lambda item: item[0])
    required_eir = max_irq // 32 + 1
    configured = re.search(r'"num-eir"\s*,\s*(0x[0-9a-fA-F]+|[0-9]+)', source)
    if not configured:
        raise RuntimeError("Could not find configured AIC num-eir in hw/arm/t8120.c")
    configured_eir = int(configured.group(1), 0)
    if configured_eir < required_eir:
        raise RuntimeError(
            f"AIC undersized: configured {configured_eir * 32} inputs, "
            f"D37AP requires {required_eir * 32} for IRQ {max_irq} ({max_irq_path})"
        )

    uart = find_node(tree, "/arm-io/uart0")
    uart_reg = uart.get("reg", {})
    uart_irq_values = uart.get("interrupts", [])
    if uart.get("device_type") != "uart" or uart.get("compatible") != "uart-1,samsung":
        raise RuntimeError("Unexpected D37AP uart0 node")
    if uart_reg.get("addr") != 0x35200000 or uart_reg.get("size") != 0x4000:
        raise RuntimeError(f"Unexpected D37AP uart0 register tuple: {uart_reg}")
    if uart_irq_values != [644]:
        raise RuntimeError(f"Unexpected D37AP uart0 interrupt: {uart_irq_values}")
    base_match = re.search(r"#define T8120_UART0_BASE \(0x([0-9a-fA-F]+)ULL\)", source)
    irq_match = re.search(r"#define T8120_UART0_IRQ\s+\((\d+)\)", source)
    if not base_match or not irq_match:
        raise RuntimeError("T8120 UART constants missing from hw/arm/t8120.c")
    configured_uart_base = int(base_match.group(1), 16)
    configured_uart_irq = int(irq_match.group(1))
    if configured_uart_base != 0x235200000 or configured_uart_irq != uart_irq_values[0]:
        raise RuntimeError("T8120 UART base/IRQ configuration does not match D37AP")
    if "apple_uart_create(T8120_UART0_BASE, t8030_irq(t8030, T8120_UART0_IRQ), serial_hd(0));" not in source:
        raise RuntimeError("T8120 does not instantiate the validated D37AP UART0 configuration")

    report = {
        "device": "iPhone15,4",
        "board": "D37AP",
        "cpu_count": len(cpus),
        "cpus": cpus,
        "aic": {
            "compatible": aic.get("compatible"),
            "reg": aic.get("reg"),
            "main_cpus": aic.get("#main-cpus"),
            "highest_referenced_interrupt": max_irq,
            "highest_interrupt_node": max_irq_path,
            "required_eir_banks": required_eir,
            "configured_eir_banks": configured_eir,
            "configured_interrupt_capacity": configured_eir * 32,
            "referenced_interrupt_count": len(aic_interrupts),
        },
        "uart0": {
            "compatible": uart.get("compatible"),
            "device_tree_reg_offset": uart_reg["addr"],
            "emulator_mmio_base": configured_uart_base,
            "size": uart_reg["size"],
            "interrupt": uart_irq_values[0],
            "configuration_matches": True,
        },
        "validation": "passed",
    }
    output = Path("artifacts/d37ap-hardware-audit.json")
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
