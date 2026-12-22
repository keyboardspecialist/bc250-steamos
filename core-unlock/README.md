# BC-250 CPU Core Unlock Integration

The Linux helper in this directory is derived from
[`rw-r-r-0644/bc250-core-unlock`](https://github.com/rw-r-r-0644/bc250-core-unlock),
commit [`87ec098`](https://github.com/rw-r-r-0644/bc250-core-unlock/commit/87ec09877df57d2e310a9b9961584a78b6d1c79d).
The original implementation and hardware research are copyright 2026
rw-r-r-0644 and licensed under the MIT license in [`LICENSE`](LICENSE).

## Toolkit Changes

The toolkit version keeps the fixed SMN target and writes the full `0xff` mask,
with these integration changes:

- Holds an exclusive lock on the PCI configuration file for the complete SMU
  transaction so it cannot race another SMU client.
- Requires the BC-250's `1002:13fe` PCI identity, skips an already-complete
  `0x000000ff` mask, and verifies the full mask after issuing the fixed write.
- Aborts if the queue is still busy after the initial timeout instead of
  issuing a command into a busy mailbox.
- Adds one-time apply, automatic boot-time unlock, status, and read-only
  persistence-gating modes plus physical-core topology checks.
- Serializes boot/manual operations and writes a persistent pending marker
  before touching the SMU. This permits at most one automatic attempt and warm
  reboot after a cold boot, preventing failed writes or unlocks from looping.
- Installs through `bc250-power.sh` into root-owned persistent storage and runs
  before CPU overclocking and the GPU governor.
- Provides a separate boot-time SMU metrics injector under `smu-metrics`.
  `cpu-unlock metrics-enable` requires eight active cores and enables the
  matching driver decoder only after the widened firmware table verifies.

`cpu-unlock test` performs only the one-time volatile write. It does not create
or enable the boot service. After a manual reboot and stability testing,
`cpu-unlock enable` refuses to install persistence unless the current boot
already exposes exactly eight physical cores.
If testing exposes instability, a full power-off restores the factory mask;
the one-time test leaves no boot service that can reapply it.

AGESA consumes the core mask before Linux starts, so initramfs is already too
late. After a full power-off resets the mask, the boot service writes it and
requests one warm reboot. AGESA then sees `0xff` and enumerates all eight cores.

## EFI Mode

`bc250-unlock-cores-efi.c` is adapted and hardened from
[`Hexxeh/bc250-efi-core-unlock`](https://github.com/Hexxeh/bc250-efi-core-unlock)
commit [`3e45131`](https://github.com/Hexxeh/bc250-efi-core-unlock/commit/3e45131678b111c50e5c285834869ecd3c487a2e),
copyright Liam McLoughlin and licensed under the MIT notice in
[`EFI-LICENSE`](EFI-LICENSE). It builds against headers fetched only from
[`yoppeh/efi`](https://github.com/yoppeh/efi) commit
[`d438479`](https://github.com/yoppeh/efi/commit/d438479f1e2b3a9c99623a5127d9e65bbeb813e7),
copyright Warren Mann and licensed under
[`EFI-HEADERS-LICENSE`](EFI-HEADERS-LICENSE). The toolkit ships no fetched header
or EFI binary.

The hardened application adds the following protections:

- Verifies the Ariel root complex at `00:00.0` (`1022:13e0`) and the BC-250 GPU
  at `01:00.0` (`1002:13fe`) before any SMN/SMU access, skips an
  already-complete `0x000000ff` mask, and verifies the result.
- Retains the proven queue 3 message `0x98` and SMN address `0x0115A870`, with
  bounded mailbox waits and high-bit-encoded EFI error returns.
- Persists a one-attempt UEFI guard before the SMU write. Any locked mask with
  an existing guard refuses another reset; a verified `0xff` mask clears the guard
  and returns high-bit `EFI_ABORTED` so firmware continues to the next
  `BootOrder` entry without entering the interactive-success exception path.
- Uses the toolkit-specific UEFI vendor GUID
  `4f6f6f13-1ec2-4f26-a250-bc250c0e77ff` and variable name
  `BC250CoreUnlockAttempt`.

`cpu-unlock efi-enable` requires exactly eight active physical cores. It compiles
the local source with clang/lld, verifies an x86-64 PE EFI application, and
stores a master image and ownership state under
`/var/lib/bc250-control/core-unlock`. It installs the namespaced loader at
`/efi/EFI/bc250/bc250-core-unlock.efi`, then creates and verifies its recorded
`Boot####` entry. The mounted path must be a writable FAT filesystem on a
standard GPT ESP or the active SteamOS EFI slot; its canonical source, parent
disk, partition number, and PARTUUID are recorded. Completeness additionally
requires an active entry first in `BootOrder`. If a SteamOS update swaps the A/B
slot roles, status revalidates the recorded loader read-only on `other/efi`;
the fixed firmware entry remains effective because it names the partition by
PARTUUID. Rollback and removal delete only an entry whose exact label, loader,
partition number, and PARTUUID match; uncertainty retains the loader and
ownership/recovery state for manual review.

When SteamOS lacks `clang` or `lld-link`, the build does not install them into
the nearly full root filesystem. It instead downloads signature-verified
`clang`, `clang-libs` (LLVM 23+ channels only; older channels such as 3.9 keep
libclang in `clang`), `lld`, and `llvm-libs` packages from the active SteamOS
channel, unpacks them (about 425 MiB) into a root-only temporary directory under
`/var/tmp` on the home partition, and deletes it after the build.

EFI mode runs before Linux. Its first pass after cold power writes the mask and
requests a warm reset; its second pass sees the completed mask and lets firmware
continue to SteamOS. This eliminates the extra Linux boot used to apply the
mask, but not the warm reset AGESA requires. After validating all eight cores,
choose either the standard Linux/systemd method or the EFI pre-boot alternative.
These automatic unlock methods are mutually exclusive and cannot be enabled
together.

## Upstream review (2026-10-21)

- Linux upstream was reviewed through
  [`569785a36bd19008f8d83eb91c0b3ee80596c430`](https://github.com/rw-r-r-0644/bc250-core-unlock/commit/569785a36bd19008f8d83eb91c0b3ee80596c430).
  The derived source baseline remains `87ec09877df57d2e310a9b9961584a78b6d1c79d`,
  not a claim of tracking the latest script. Upstream changed the Q3 `0x98`
  target from the `0x0115a870` mirror to the `0x0005a870` base address, accepts
  the low-byte `0xff` result, and offers `-f` for non-`0x77` masks. We retain
  the established mirror and **full-word** readback in both toolkit helpers;
  no address/semantics change is adopted without hardware validation. The
  toolkit deliberately already supports non-factory masks after its manual
  stability-testing/persistence gate; upstream's force option is not imported.
  Disabled cores can be defective and can silently corrupt results or data.
- EFI upstream was reviewed through
  [`671936bd2655542326496518afdd2d8c9510b7d5`](https://github.com/Hexxeh/bc250-efi-core-unlock/commit/671936bd2655542326496518afdd2d8c9510b7d5).
  The adapted source baseline remains `3e45131678b111c50e5c285834869ecd3c487a2e`.
  New upstream code unlocks secure SMU access, writes the mask through a
  different primitive, and unconditionally injects telemetry patches before
  OS boot. These writes are **not** imported: our separate opt-in Linux
  `smu-metrics` injector checks firmware, expected original bytes, eight-core
  topology, and driver ABI. The EFI application's one-attempt guard,
  `EFI_ABORTED` continuation, and exact ownership/removal transaction remain
  unchanged.
- Header pin advanced from `761b114e3b186adb82516d5fa8e7a4c559f56ba5` to
  `d438479f1e2b3a9c99623a5127d9e65bbeb813e7`. The complete diff adds only the
  `EFI_ERROR(Status)` macro: no structure, calling convention, license, or
  binary ABI change. Our explicit 64-bit error-status encoding is retained.
