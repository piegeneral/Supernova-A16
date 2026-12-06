# D37AP Hardware Audit

Source: Apple iPhone15,4 (D37AP) restore firmware, iOS 27.2.1 build 24B156.
The DeviceTree and kernelcache members were extracted from the IPSW with HTTP range
requests and checked against the corresponding BuildManifest.plist SHA-384 digests.
The full IPSW was not downloaded.

## Confirmed DeviceTree facts

### CPU topology

The parsed `/cpus` node contains six CPU nodes:

| CPU node | Compatible | `reg` / MPIDR value | Cluster |
|---|---|---:|---|
| cpu0 | apple,sawtooth | 0x000 | 0 / E |
| cpu1 | apple,sawtooth | 0x001 | 0 / E |
| cpu2 | apple,sawtooth | 0x002 | 0 / E |
| cpu3 | apple,sawtooth | 0x003 | 0 / E |
| cpu4 | apple,everest | 0x100 | 1 / P |
| cpu5 | apple,everest | 0x101 | 1 / P |

The current machine creation logic uses four E-cluster CPUs followed by two P-cluster
CPUs, with MPIDR values matching the DeviceTree. This part of the topology agrees
with the inspected firmware data. It does not prove the CPU model's instruction or
system-register behavior is complete.

### AIC interrupt controller

The DeviceTree reports:

- `compatible`: `aic,2`
- `reg`: address `0x3b0c0000`, size `0x20000`
- `#main-cpus`: 6
- phandle: 32

The parsed DeviceTree has AIC-parented interrupt IDs through 892. The emulator's
AIC model allocates 32 inputs per EIR bank, so 28 banks (896 inputs) are required.
The machine configures `num-eir = 0x1c`; the previous `0x12` allocation
provided only 576 inputs and could not represent the D37AP interrupt range. The
AIC model's register decoder was also expanded to cover the full 10-bit external
interrupt ID field (0–1023). Runtime allocation remains controlled by
`num-eir`, so T8030 configurations can continue to allocate fewer banks.

The per-CPU MMIO windows in the emulator are not the same field as the single
DeviceTree `reg` tuple; their relationship still needs verification against the
AIC implementation and firmware before changing those mappings.

### UART

The DeviceTree contains one AP UART node:

- Node: `/arm-io/uart0`
- `compatible`: `uart-1,samsung`
- Child-bus register offset: `0x35200000`
- Size: `0x4000`
- Interrupt: `644`

The emulator previously created nine UARTs at successive addresses and assigned
interrupts beginning at `0x1b3`, inherited from the older T8030 layout. That does
not match the D37AP DeviceTree. The T8120 machine now creates one UART at
`0x235200000` and connects it to AIC input `644`.

This is a source-data correction; early XNU serial output has not yet been
demonstrated in a QEMU boot.

## Not yet safe to change

### DRAM layout

The JSON parser output for the top-level `/memory` node exposes `reg: 0`, which
does not provide a usable base/size tuple. The existing `DRAM_BASE` and RAM
configuration must not be changed based on this incomplete representation.
We need a raw-cell-aware extraction of the memory node and corroborating firmware
data before changing DRAM placement or size.

### AIC MMIO layout

The AIC's DeviceTree register tuple and the emulator's per-CPU MMIO mappings need
to be reconciled by inspecting the AIC model's MMIO region definitions and the
DeviceTree address translation. No speculative AIC address change is made here.

### Kernelcache

The firmware workflow retains the exact extracted DeviceTree IM4P and raw
kernelcache member in its Actions artifact, alongside their JSON report and
parsed DeviceTree. The raw kernelcache was successfully decompressed by the
pinned `ipsw` parser into a 69,058,560-byte Mach-O image. Its version metadata
reports Darwin 27.2.0, XNU 13432.42.3~28, RELEASE, ARM64, CPU T8120. This is
kernel-image extraction and inspection only; it is not evidence that XNU has
executed in QEMU.

The decompressed Mach-O fileset also contains entries for
`com.apple.driver.AppleT8120`, `AppleT8120PMGR`, `AppleT8120CLPC`,
`AppleT8120PCIe`, `AppleInterruptControllerV2`, and
`AppleSamsungSerial`. This confirms that the matching T8120, AIC-v2, and
Samsung serial driver families are present in this exact kernel image.

## Next engineering checkpoints

1. Confirm Linux and Windows builds for the AIC/UART corrections and headless T8120 smoke test.
2. Confirm the firmware workflow uploads both verified binary members.
3. Inspect the AIC MMIO model and reconcile its register windows with D37AP data.
4. Extract DRAM cells without lossy JSON conversion.
5. Add early boot diagnostics and perform an actual QEMU kernel boot test.

## SpringBoardFoundation compatibility audit

The filesystem patcher currently requires the private framework
`/System/Library/PrivateFrameworks/SpringBoardFoundation.framework/SpringBoardFoundation`
and the symbol
`+[SBFCARenderer shouldUseXPCServiceForRendering]` (see `fspatcher/main.cpp`).

The firmware workflow described above does not stage a decrypted system volume or
its dyld shared cache, so the symbol's presence in iOS 27.2.1 build 24B156 has not
yet been established by this audit. Do not rename, remove, or make this patch
optional until the matching target cache has been checked.

A read-only check is available in the filesystem patcher:

```sh
fspatcher --disk <target-system-volume-image> --audit-springboardfoundation
```

The command checks the framework image and resolves the exact symbol using the
cache analyser's symbol tables. It exits before the patcher's revert/write path and
must not modify the supplied image. A successful result proves that the framework
and symbol are discoverable in that cache; it does not prove the function's runtime
semantics or that SpringBoard will boot successfully.

## SpringBoardFoundation cache extraction

The dedicated workflow `.github/workflows/d37ap-springboardfoundation.yml` targets
only iPhone15,4 / D37AP, iOS 27.2.1 build 24B156. It refuses to silently
substitute a newer firmware build.

The workflow uses the pinned `blacktop/ipsw` revision
`b7c78d3da084aaab765a526bbda30dc6785eec20` and its remote APFS range extraction
mode. It attempts the normal filesystem image first and the SystemOS image second,
requesting only physical files matching the expected arm64e dyld cache path and
its subcache/symbol companions. It does not download the full IPSW or whole DMG.

The workflow also builds `inferno-fs-patcher` and runs its read-only compatibility
check against the extracted directory using `--cache-root`. The new host-root
mapping in `fspatcher/storage.hpp` lets the existing `CacheAnalyser` read those
extracted files without mounting or modifying an APFS image. The audit exits before
the patcher's revert/write path.

Artifacts include the main cache, any extracted companions, extraction logs,
`ipsw dyld info` output, the patcher's audit log, and
`d37ap-springboardfoundation-cache-audit.json`. If extraction is blocked by an
unsupported layout or missing decryption material, the report records that result
instead of substituting another firmware or claiming success. A successful symbol
lookup verifies cache-level compatibility only; it does not prove SpringBoard
runtime boot.
