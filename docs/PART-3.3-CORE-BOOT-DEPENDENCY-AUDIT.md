# Part 3.3 — Core Boot Dependency Audit

## Objective

Improve the evidence-backed probability of reaching a genuine SpringBoard session on
iPhone15,4 / D37AP running iOS 27.2.1 build 24B156.

This part is about the real boot dependency chain. It is not a UI feature, crash-dialog
implementation, generic CI cleanup, or a claim that SpringBoard can already boot.

## Working rules

1. Keep all work on this feature branch until reviewed. Do not modify `master` directly.
2. Do not guess physical addresses, DRAM size/base, register behavior, firmware paths,
   CPU feature bits, or boot arguments.
3. For each proposed change, record the target-firmware evidence, source-code location,
   expected boot stage affected, and a test that can falsify the change.
4. Separate confirmed hardware facts from emulator assumptions and unknowns.
5. Prefer small changes that unlock a measurable boot checkpoint. Do not add placeholder
   devices or silently treat unimplemented MMIO as success.
6. A successful compile or firmware extraction is not a successful XNU boot. A kernel
   reaching an early diagnostic is not a successful userspace or SpringBoard boot.

## Dependency chain and work order

### 3.3.1 — Physical memory map and carveouts

**Why it matters:** XNU cannot establish its page tables, kernel allocator, and protected
regions correctly if the RAM map, reserved regions, or carveouts are wrong.

**Audit targets:**
- Raw-cell-aware decoding of the D37AP DeviceTree `/memory` node, including parent
  `#address-cells` and `#size-cells`.
- Cross-check the decoded range against firmware boot metadata and the machine's RAM
  allocation, not just a lossy JSON rendering.
- Reconcile the current `DRAM_BASE`, 6 GiB limit, `dram_base`/`dram_size`, framebuffer,
  panic log, SEP, SPTM/TZ0, and other reserved carveouts.
- Check for overlaps, holes, truncation, alignment, and addresses outside installed RAM.

**Exit evidence:** a report with exact base/size cells, decoded ranges, corroborating
source(s), and an automated overlap/bounds check. No memory constants change until the
evidence is conclusive.

### 3.3.2 — CPU model and XNU entry state

**Why it matters:** A correct kernel image still cannot run if the emulated CPU lacks
required AArch64 instructions, system registers, exception-level behavior, timers, or
the expected initial register state.

**Audit targets:**
- Compare the selected Apple A16 CPU model against the D37AP kernel's required CPU
  features and the actual T8120/A16 core topology.
- Inspect reset state, exception level, MMU/cache state, vector setup, timer frequency,
  MPIDR values, cluster mapping, PSCI/power-on behavior, and secondary CPU handoff.
- Identify CPU features or system registers that are merely passed through, stubbed, or
  inherited from older Apple SoC models.

**Exit evidence:** a feature/register matrix tied to firmware or kernel evidence and
focused tests for reset and CPU bring-up. Do not advertise full CPU compatibility.

### 3.3.3 — Interrupt controller and timekeeping

**Why it matters:** XNU's scheduler, inter-processor coordination, timers, and device
drivers depend on correct interrupt delivery.

**Audit targets:**
- Reconcile D37AP AIC-v2 DeviceTree register tuples and address translation with the
  emulator's per-CPU MMIO windows.
- Verify AIC capabilities, interrupt vector limits, EIR bank allocation, destination
  routing, masking/acknowledgement, IPI delivery, and per-CPU register windows.
- Verify architectural timer frequency and AIC timer behavior against the target.
- Keep the known six-CPU / interrupt-ID-through-892 facts distinct from unverified
  register-window behavior.

**Exit evidence:** a documented register map and deterministic tests for IRQ, IPI,
mask/unmask, acknowledgement, and timer delivery.

### 3.3.4 — DMA translation and protected I/O

**Why it matters:** Storage, display, and coprocessor devices may fail or hang when DMA
addresses are translated incorrectly or access is denied.

**Audit targets:**
- DART instance locations, page sizes, SID masks/remapping, TTBR/PTE walks, TLB
  invalidation, fault reporting, and interrupt behavior.
- SART region decoding, access permissions, and IOMMU notification behavior.
- DMA paths used by the boot-critical storage and firmware devices before broad
  peripheral coverage.

**Exit evidence:** targeted translation and fault tests using firmware-derived
configurations. Do not bypass protection merely to suppress a device error.

### 3.3.5 — iBoot-to-XNU handoff

**Why it matters:** Kernel loading is only one part of boot. The entry address, boot
arguments, DeviceTree, memory map, trust cache, nonce/ticket metadata, and protected
monitor handoff must agree.

**Audit targets:**
- Kernel Mach-O/fileset segment placement and entry-point calculation.
- DeviceTree mutation and serialization, including `chosen/memory-map`, CPU nodes,
  boot arguments, and carveout records.
- Boot arguments and target-specific required images.
- SPTM/TXM loading and handoff when the target kernel requires them.
- Initial CPU registers and exception/MMU state at the XNU entry point.

**Exit evidence:** a reproducible handoff audit that checks every referenced physical
range and required image before transferring control, plus traceable entry diagnostics.

### 3.3.6 — Boot-critical storage and filesystem path

**Why it matters:** SpringBoard cannot launch unless the kernel can mount the intended
system/data volumes and the required files are discoverable.

**Audit targets:**
- NVMe/ANS and its PCIe, DART, SART, and interrupt dependencies.
- APFS container/volume/snapshot discovery and the exact system volume selected.
- Required boot manifests, trust cache, dyld shared cache, and system framework files.
- Distinguish extraction/decryption availability from guest-side filesystem support.

**Exit evidence:** a verified guest-visible root-volume path and logs showing the required
system files can be read by the guest. Host-side file extraction alone is insufficient.

### 3.3.7 — SpringBoard userspace prerequisites

**Why it matters:** A running XNU kernel does not imply that launchd or SpringBoard can
start.

**Audit targets:**
- launchd and essential system service startup dependencies.
- dyld shared-cache mapping and required subcache availability.
- The exact SpringBoard and SpringBoardFoundation images and required symbols.
- The existing SpringBoardFoundation patch's target-build compatibility.
- Graphics/display services only after the base userspace path is understood.

**Exit evidence:** logs showing launchd startup, successful mapping/loading of required
images, and an actual SpringBoard process start. A symbol lookup in a host-side cache
audit is not runtime proof.

## First priority

Start with **3.3.1 (physical memory map and carveouts)** and **3.3.3 (AIC MMIO layout)**.
Both are concrete hardware-contract questions already identified in the D37AP audit.
The current `ipsw` DeviceTree parser preserves each property's raw byte length while
reading it, but its generic value decoder maps an all-zero property to the scalar `0`.
Therefore the JSON value alone cannot establish a RAM range. The exact `/memory`
property bytes and their length must be captured from the decoded DeviceTree payload.
The AIC per-CPU windows also remain unreconciled with the target DeviceTree. Resolve
both questions before changing RAM or interrupt mappings.

Then proceed through CPU/entry state and DMA, followed by the iBoot handoff and
boot-critical storage path. Userspace and SpringBoard dependencies come after the
kernel and root filesystem path have evidence of working.

## Current known state

- Target: iPhone15,4 / D37AP, iOS 27.2.1 build 24B156.
- Six CPU nodes are present in the inspected DeviceTree: four Sawtooth E cores and
  two Everest P cores.
- D37AP AIC DeviceTree reports `aic,2`, six main CPUs, and interrupt IDs through 892;
  28 EIR banks are configured in the current machine model.
- The D37AP UART node reports `uart-1,samsung`, child offset `0x35200000`, and IRQ
  644; the machine now creates one UART at the translated address.
- The kernelcache was extracted and inspected, but has not been demonstrated executing
  in QEMU.
- DRAM base/size and the AIC per-CPU MMIO mapping relationship remain unverified.
- Source inspection of the pinned `blacktop/ipsw` parser confirms `readNodeProperty`
  retains the exact property value bytes (excluding alignment padding), while
  `parseValue` returns scalar `0` for any all-zero byte sequence. The existing JSON
  report therefore does not expose the raw `/memory/reg` bytes or their length. This
  is a tooling-observability gap, not proof that the firmware contains a valid RAM
  tuple that the parser accidentally discarded. The next memory step must preserve
  and report the raw property bytes before attempting cell decoding.
- The machine implementation in `hw/arm/t8120.c` still contains T8030-derived names,
  assumptions, and hardcoded peripheral configuration. Each item must be checked
  individually; inherited code is not automatically wrong, but it is not target proof.
- Part 3.2 PR #3 is still open and its dedicated SpringBoardFoundation cache workflow
  was pending at the last status check. Its outcome must be checked separately; this
  plan does not treat that audit as complete.

## What this part does not claim

No change in this plan proves that XNU boots, that launchd starts, or that SpringBoard
runs. The goal is to turn unknown hardware and boot assumptions into verified
contracts, then fix the ones that block the next observable boot checkpoint.


## Source-level findings from the first implementation pass

The following are confirmed by reading the current branch source. They are audit
findings, not yet proven firmware incompatibilities:

- `hw/arm/t8120.c` sets `DRAM_BASE` to `0x800000000`, maps `machine->ram` there,
  and passes `machine->maxram_size` as the boot-info DRAM size. The physical memory
  report remains unresolved, so this is a high-priority unverified assumption.
- The same file maps two AIC MMIO regions into each CPU's private address space at
  `0x23B100000` and `0x23B108000`. `apple_aic_realize` creates a per-CPU 0x8000
  register window and a separate 0x1000 timebase window. The precise mapping must be
  compared with every D37AP AIC `reg` tuple and its address translation; matching
  offsets by visual inspection is not sufficient.
- `hw/intc/apple_aic.c` hardcodes `kCNTFRQ = 24000000` for its emulated AIC timer.
  `hw/arm/a13.c` also initializes the CPU generic timer frequency to 24 MHz, and
  `t8030_update_device_tree` publishes the CPU's `gt_cntfrq_hz` as
  `timebase-frequency`. These values are internally consistent in source, but
  target-firmware confirmation is still required before changing them.
- The AIC device model exposes one 0x8000 MMIO window and one 0x1000 timebase window
  per CPU. The machine maps both regions into each CPU's private address space, not
  into the global system address space. That distinction must be retained when
  interpreting the DeviceTree's parent-bus `ranges` and AIC `reg` entries.
- `t8030_update_device_tree` also writes several fixed 24 MHz peripheral/bus/memory
  frequencies and hardcodes AIC-related properties. These should be checked against
  D37AP firmware one property at a time; do not bulk-replace them based on the SoC name.

### Next verification gate

Before any AIC or DRAM code change, obtain the actual run artifact from the
D37AP firmware workflow for the exact target build and extend its report to include:
the full AIC `reg` property representation, parent `#address-cells` and
`#size-cells`, relevant ancestor `ranges`, the AIC node's interrupt-controller
properties, and the CPU timer frequency properties. Then compare the translated
physical windows against the emulator's per-CPU mappings. For DRAM, preserve and
inspect the original DeviceTree component bytes and any bootloader/kernel memory-map
records; the current parsed JSON alone is insufficient.

No RAM or AIC constants were changed during this pass because the available evidence
does not yet prove a replacement value.
