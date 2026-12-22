# AMDGPU corrections

Corrects Cyan Skillfish GPU telemetry and the GFX1013 compute-queue lifecycle
through one patched `amdgpu` module. On older supported kernels it also
corrects DisplayPort video/audio timing. GPU
activity comes from GC status sampling and GFX clock comes from a validated
direct SMU query while retaining the firmware's published `SmuMetrics_t`
layout. The GFX1013 async-compute repair also requires patched Mesa RADV and
`amdgpu.sched_policy=2`. Module installation deliberately leaves that policy
off. `bc250-mesh-shader.sh setup` enables it only after the matching RADV
runtime is installed, preventing either half from being activated alone.

## Install

Run from the logged-in user session:

```bash
cd ~/.local/share/bc250-fixes/bc250-steamos/bc250-audio-fix
./patch-driver.sh
sudo reboot
```

`patch-driver.sh` restores the SteamOS build toolchain if an OS update removed it,
fetches matching sources and host-channel dependencies, applies an older-kernel
host-tool compatibility backport only when needed, builds the module, validates
it, and invokes `sudo` for privileged steps. If Valve omitted the exact headers
package, it builds the exact kernel source completely to generate the missing
symbol inventory. That fallback can take hours and requires about 40 GiB of free
temporary space.

When a source build needs to recreate a Rust-enabled kernel configuration
(including the automatic headerless fallback), `fetch-build-deps.sh --rust`
extracts `rust`, `rust-src`, `rust-bindgen`, `clang-libs` (or `clang` on
pre-LLVM-23 channels such as `extra-3.9`, which have no separate `clang-libs`),
`llvm-libs` and `lld` from the installed SteamOS channel into a private `rust-deps/` tree before
running Kconfig. That toolchain is about 700 MiB, so it lives beside this script
on `/home`; it is never installed with pacman, because the SteamOS rootfs has only
a few hundred MiB free. `rust-env.sh` puts it on `PATH` and checks that rustc
uses its private sysroot, that bindgen can load libclang, and that host programs
link. The kernel's `rustavailable` check and exact configuration comparison must
pass; mismatched compiler or bindgen versions remain a build error.

### Build dependencies after a SteamOS update

Dependencies follow the installed `pacman-conf --repo-list` configuration. For
SteamOS 3.9.5 this selects `extra-3.9` and `core-3.9`, **not** rolling `*-main`.
Mixing main's newer Python/glibc packages with the stable image can fail in
Kbuild with `GLIBC_2.44 not found` even when `python3 --version` succeeds.

`fetch-build-deps.sh` verifies package SHA-256s against the selected repository
metadata, builds a fresh private `deps/` tree, and checks tool execution, Python
extension imports, Perl modules/libraries, and host C headers before publishing
it. It never replaces the system libc. A changed channel/package set or a legacy
unversioned extraction cache is rebuilt automatically, ignoring stale `.done`
markers. The previous cache is retained under `.deps-previous.*` for inspection;
cleanup does not remove those backups.

To repair only dependencies without cleaning or downloading the kernel again:

```bash
./fetch-build-deps.sh
./fetch-build-deps.sh --rust   # only needed for Rust-enabled source builds
```

A superseded `rust-deps/` tree is deleted after a successful refresh instead of
being kept as a backup, since it is large and its verified archives remain cached.

Cross-host fetching can explicitly select a matching pair, for example
`DEP_REPOS='extra-3.9 core-3.9' ./fetch-build-deps.sh`. Mixed channels are refused.
The libbpf C23 backport is already upstream in the inspected Valve 6.18.53 and
7.2.7 sources and is skipped there. It remains available for older supported
kernels; the kernel's own libbpf is still built when Kbuild needs it.

Kernels 7.2 and 7.3 can also build experimental DCN201 DSC and HDMI 2.1 PCON support for
4K at 120 Hz. It is omitted by default because it may cause display instability.
The exact acknowledgement is required for both build and install:

```bash
./patch-driver.sh --acknowledge-dcn201-display-risk
```

The resulting module records its display composition. Installing an experimental
artifact directly also requires `install.sh --acknowledge-dcn201-display-risk`.

## Kernel Support

| SteamOS | Kernel | Patch |
|---|---|---|
| 3.8.x | `linux-neptune-616` | [`bc250-dp-audio-clock-6.16.patch`](bc250-dp-audio-clock-6.16.patch) and [`0002-bc250-audio.patch`](0002-bc250-audio.patch) |
| 3.9.x | `linux-neptune-618` | [`0002-bc250-audio.patch`](0002-bc250-audio.patch) |
| Valve 7.2 integration | `7.2` | No DisplayPort audio patch required; experimental DSC/HDMI 2.1 PCON is opt-in |
| Valve 7.3 integration | `7.3` | Same driver patch composition as 7.2; build against exact prepared Valve headers when available |

Valve's recent 7.2 and 7.3 kernels enable Rust. When exact prepared headers are
available, the AMDGPU build uses those rather than regenerating the kernel
configuration. The package's release, configuration and symbol table must match
the running kernel and fetched symbols.

All supported versions apply the Cyan Skillfish telemetry patches. They preserve
the firmware's published metrics-table transfer size, query and validate the
GFX clock through the SMU, expose the 350-2230 MHz SCLK range, sample GPU
activity from GC status, guard partial TTM cleanup, and apply the three-part
GFX1013 PASID/GFXOFF compute-queue repair. They also carry an experimental KFD
HWS runlist TLB-flush workaround, disabled by default.
The build selects the kernel-specific patch set and produces
`amdgpu.ko.zst` for that exact release.

### DisplayPort Audio

The 6.16 display patch backports upstream commit `9c7be0efa6f0`, routing
Cyan Skillfish through its DCN 2.01 clock manager so the driver uses the real
DP reference clock instead of the dcn3 730 MHz default.

`0002-bc250-audio.patch` backports stable-tagged upstream commit
[`ff209cd04845`](https://github.com/torvalds/linux/commit/ff209cd04845d819acc2fcc19b25904b4b7c3ea9).
BC-250 VBIOS reports DP reference-clock downspread, but hardware testing found
that the clock is not actually downspread. Correcting the audio DTO for the
reported spread therefore causes audio to drift from video. The upstream quirk
sets `ignore_dpref_ss` only for `AMD_APU_IS_CYAN_SKILLFISH2`; it does not rewrite
the clock manager's spread-spectrum state.

For receivers that require a compressed surround bitstream, the separate
[`hdmi-ac3`](../hdmi-ac3/) component enables real-time Dolby Digital 5.1 after
this kernel correction is installed and active. Its ALSA and WirePlumber setup
is adapted from the
[`rpf16rj/bc250-steamos-real-toolkit` HDMI AC-3 guide](https://github.com/rpf16rj/bc250-steamos-real-toolkit/tree/main/extras/hdmi-ac3-encoding).

## GPU Metrics Patches

Display/audio and telemetry corrections share the same per-kernel `amdgpu`
override.

### Runtime Patch Set

| Patch | Operation |
|---|---|
| `bc250-cyan-skillfish-gpu-telemetry.patch` / `-7.2.patch` | Apply bounded GC activity sampling while retaining `SmuMetrics_t` |
| `bc250-cyan-skillfish-gfxclk.patch` / `-7.2.patch` | Apply range-checked direct SMU GFX-clock reporting |
| `bc250-cyan-skillfish-sclk-range.patch` | Widen the kernel SCLK interface to 350-2230 MHz |
| `bc250-cyan-skillfish-8core-metrics-6.16.patch` / `-6.18.patch` / base patch for 7.2 and 7.3 | Decode the widened Robin 1/3 eight-core metrics ABI using each kernel's allocation and power-sensor APIs |
| `bc250-amdgpu-ttm-null-page-guard.patch` | Safely clean up partially populated TTM page vectors |
| `0001-gfx1013-mmio-pasid-route.patch` | Route GFX1013 PASID invalidation through MMIO |
| `0002-gfx1013-compute-gfxoff-guard.patch` | Manage GFXOFF across the BC-250 compute lifecycle |
| `bc250-gfx1013-compute-gfxoff-guard-7.3.9.patch` | The same guard rebased onto Valve 7.3.9+, used only when `0002` does not apply |
| `0003-gfx1013-scoped-pasid-type0.patch` | Scope type-0 invalidation to the GFX1013 PASID path |
| `bc250-gfx1013-attestation.patch` | Expose the loaded repair commit as a read-only module parameter |
| `bc250-kfd-flush-by-runlist-6.16.patch` / `6.18.patch` | Add the opt-in BC-250 KFD HWS runlist TLB flush; 7.2 and 7.3 retain the 6.18 patch API |
| `bc250-dcn201-pcon-hdmi21.patch` | Opt-in DP-to-HDMI 2.1 PCON support on DCN201 for kernels 7.2 and 7.3 |
| `bc250-dcn201-dsc-enable.patch` | Opt-in DSC resources on DCN201 for kernels 7.2 and 7.3 |

The SCLK and TTM changes are adapted from the stable `linux-cachyos` patch set
in [`MastaG/linux-cachyos-bc250`](https://github.com/MastaG/linux-cachyos-bc250/tree/main/patches/linux-cachyos).
The kernel SCLK interface and toolkit governor use the same conservative
350 MHz floor.

The KFD runlist workaround is adapted from the stable `linux-cachyos` patch set
in the same repository. Separate 6.16 and 6.18 variants account for the KFD TLB
flush API change; Valve 7.2 and 7.3 retain the 6.18 API. They are applied with zero
fuzz.

The GFX1013 series is fetched from
[`DryhoppedIPA/bc250-gfx1013-fix`](https://github.com/DryhoppedIPA/bc250-gfx1013-fix)
at commit
[`d3e6dc0`](https://github.com/DryhoppedIPA/bc250-gfx1013-fix/commit/d3e6dc062c34d2523db0abe5741d1f5b0dea00d9)
and verified by SHA-256 before application. DryhoppedIPA developed the scoped
V33 kernel repair through direct BC-250 hardware testing. The fetched kernel
patches are `GPL-2.0-only`; they are not relicensed by this toolkit.

Valve 7.3.9 removed the GC 12 clause from `amdgpu_amdkfd_set_compute_idle()`,
so upstream `0002` no longer applies there. When it does not apply, the build
falls back to `bc250-gfx1013-compute-gfxoff-guard-7.3.9.patch` with zero fuzz.
It is derived from DryhoppedIPA's `0002` (`GPL-2.0-only`), keeps the identical
BC-250 GFXOFF behaviour and Valve's remaining GC 11 condition, and carries the
same `COMPUTE_GFXOFF_GUARD` marker the build verifies. The loaded-module
attestation still reports commit `d3e6dc0`.

### Runtime Data

| Export | Source | Representation |
|---|---|---|
| `AMDGPU_PP_SENSOR_GPU_LOAD` | `GRBM_STATUS.GUI_ACTIVE` sampling | `0-100` percent |
| `gpu_metrics_v2_2.average_gfx_activity` | `GRBM_STATUS.GUI_ACTIVE` sampling | `0-10000` centipercent |
| `METRICS_CURR_GFXCLK` | `PPSMC_MSG_GetGfxFrequency` | Point-in-time MHz |
| `gpu_metrics_v2_2.current_gfxclk` | `PPSMC_MSG_GetGfxFrequency` | Point-in-time MHz |
| `gpu_metrics_v2_2.average_gfxclk_frequency` | `PPSMC_MSG_GetGfxFrequency` | Point-in-time MHz |

### Activity Sampling

`gpu-telemetry` samples `GRBM_STATUS.GUI_ACTIVE` 32 times at 50-microsecond
intervals. The approximately 1.55-millisecond window supplies both activity
exports. The `average_gfx_activity` member name follows the
`gpu_metrics_v2_2` ABI; its value represents this sampling window.

### GFX Clock Query

`gfxclk` maps `SMU_MSG_GetGfxclkFrequency` to Cyan Skillfish firmware command
`PPSMC_MSG_GetGfxFrequency`. One SMU reply populates `METRICS_CURR_GFXCLK`,
`current_gfxclk`, and `average_gfxclk_frequency`. Query errors and replies
outside the patched 350-2230 MHz range propagate to the metrics caller. The
widened kernel range also lets SMU governors use their lower-power and
overclocking ranges through the kernel frequency interface.

### Compute Queues

The GFX1013 repair keeps PASID TLB invalidation off the KIQ path, guards GFXOFF
during KFD compute activity, and uses the GFXHUB semaphore/type-0 transaction
only for BC-250 PASID invalidation. The three patches are mandatory and applied
in upstream order. A stable TTM guard also handles partially populated page
vectors during allocation-failure cleanup. The module installer does not change
scheduler policy.

The kernel repair does not expose compute queues by itself. The optional,
recommended Mesa / RADV workflow in `bc250-mesh-shader.sh` builds the matching
userspace half that enables asynchronous compute. After installing RADV, it
writes `/etc/default/grub.d/bc250-amdgpu.cfg`, verifies exactly one
`amdgpu.sched_policy=2` on every generated Linux boot line, and registers the
drop-in for atomic updates. Its environment generator requires the installed
and active patched module plus active policy `2` before exposing RADV. Never
point an application at the alternate ICD while a stock kernel module is
active; upstream reports that combination can hang the GPU.

### Experimental KFD HWS TLB Flush

The module includes an opt-in workaround for stale ROCm/KFD translations after
GPU memory is unmapped. It rebuilds an already-active HWS runlist only on the
BC-250 PCI device with GFX1013, and does nothing under MES, with no active
runlist, or with `amdgpu.sched_policy=2` (`KFD_SCHED_POLICY_NO_HWS`). The module
parameter defaults to off.

Toggle the persistent boot option from **Graphics Stack > Advanced AMDGPU Boot
Options > KFD Runlist Workaround**
or with `../bc250-toolkit.sh kfd-runlist`. Enabling writes
`amdgpu.bc250_flush_by_runlist=1` and requires a reboot. The toolkit refuses to
enable it while policy `2` is configured. RADV setup can replace the workaround
with policy `2`; the two options are never emitted together.

## Commands

| Command | Action |
|---|---|
| `./patch-driver.sh` | Fetch, build, validate, and install |
| `./patch-driver.sh status` | Report module overrides and scheduler-policy state |
| `../bc250-toolkit.sh kfd-runlist` | Toggle the experimental persistent KFD HWS runlist workaround |
| `./patch-driver.sh uninstall` | Noninteractively restore stock modules for all installed kernels |
| `./fetch-sources.sh` | Fetch the matching kernel source, symbols, and dependencies |
| `./fetch-build-deps.sh` | Verify or rebuild private dependencies for the installed SteamOS channel |
| `./fetch-build-deps.sh --rust` | Verify or rebuild the private kernel Rust toolchain in `rust-deps/` |
| `./ensure-build-prereqs.sh` | Restore a missing SteamOS host build toolchain |
| `./prepare-kernel.sh` | Prepare an exact Kbuild tree for external modules |
| `./build.sh` | Build and validate `amdgpu.ko.zst` |
| `./check-module.sh amdgpu.ko.zst` | Validate vermagic and ABI compatibility |
| `sudo ./install.sh` | Install the module and rebuild the initramfs |
| `sudo ./rollback.sh` | Restore the stock module for the running kernel |
| `sudo ./rollback.sh <kernel-release>` | Restore the stock module for a selected kernel |
| `sudo ./rollback.sh --all` | Restore stock modules for every installed kernel override |
| `sudo ./cleanup-other-slot.sh` | Restore the stock module in the alternate SteamOS slot |
| `./clean.sh` | Reset build state and retain downloaded packages |
| `./clean.sh --all` | Remove the kernel tree, dependencies, downloads, and generated builds |
| `./clean.sh --dry-run` | Preview cleanup |

Use a custom kernel-tree path as the final argument:

```bash
./patch-driver.sh /path/to/kernel-tree
./fetch-sources.sh /path/to/kernel-tree
./build.sh /path/to/kernel-tree
```

## Validation

The build and installer verify the source revision, telemetry composition,
kernel release, kernel configuration, and stock-module ABI before installation.
The loaded module exposes `bc250_amdgpu_revision=smu-8core-metrics-r1` in
addition to the GFX1013 commit. Readiness requires both, so a newly installed
module cannot be reported ready while the previous module remains loaded.

The clean eight-core metrics layout is byte-compatible with the community BIOS
layout consumed by MastaG's BC-250 telemetry patch. On a BIOS known to carry
that patch, select it with `amdgpu.bc250_8core_metrics=1`; otherwise leave the
selector disabled until the toolkit's runtime firmware patch has verified.
Eight visible cores alone do not identify the firmware table layout.
The toolkit's `cpu-unlock metrics-enable` action installs the matching
boot-time SMU injector from `core-unlock/smu-metrics`.

## Rollback

Restore the stock module and reboot:

```bash
cd ~/.local/share/bc250-fixes/bc250-steamos/bc250-audio-fix
./patch-driver.sh uninstall
sudo reboot
```

Recovery environments can target the installed kernel directly:

```bash
sudo ./rollback.sh 6.16.12-valve24.2-1-neptune-616-g57ac0765fe0d
```

For an override installed in the alternate A/B slot:

```bash
sudo ./cleanup-other-slot.sh
```

## SteamOS Updates

Rebuild after each kernel update:

```bash
cd ~/.local/share/bc250-fixes/bc250-steamos
git pull
cd bc250-audio-fix
./patch-driver.sh
sudo reboot
```

Source availability follows the Evlav kernel mirror. Run the command again after the target kernel commit appears in the mirror. When the commit exists but Valve's headers package does not, the full-build fallback runs automatically. The build uses every available CPU thread by default; set `FULL_BUILD_JOBS` to lower that or `FULL_BUILD_MIN_FREE_GB` to adjust the default 40 GiB free-space guard.

The complete fallback remains mandatory for the AMDGPU override. AIC8800 may instead use `prepare-kernel.sh --wifi`, which runs `modules_prepare` without `Module.symvers` only when `CONFIG_MODVERSIONS` is explicitly disabled.

## Files

| File | Purpose |
|---|---|
| `patch-driver.sh` | Complete build and installation workflow |
| `fetch-sources.sh` | Source, symbol, and dependency acquisition |
| `fetch-build-deps.sh` | Channel-matched, checksum-verified, staged build dependency acquisition |
| `rust-env.sh` | Private Rust toolchain environment and runtime checks |
| `ensure-build-prereqs.sh` | Conditional base SteamOS host-toolchain installation (never Rust/LLVM) |
| `prepare-kernel.sh` | Shared exact Kbuild preparation for Wi-Fi and GPU modules |
| `build.sh` | Patch application, module build, packaging, and validation |
| `bc250-libbpf-c23-const.patch` | Older-kernel GCC 15/C23 backport; skipped when already upstream |
| `check-module.sh` | Vermagic and ABI validation |
| `install.sh` | Module override installation and initramfs generation |
| `mkinitcpio-compat.sh` | Initramfs generation with SteamOS 7.2 BLAKE2 hook compatibility |
| `boot-config.sh` | Persistent `amdgpu.sched_policy=2` GRUB configuration |
| `rollback.sh` | Stock-module restoration |
| `cleanup-other-slot.sh` | Alternate-slot restoration |
| `clean.sh` | Generated-state cleanup |
| `build-env.sh` | Local build environment |
| `bc250-dp-audio-clock-6.16.patch` | SteamOS 3.8.x DCN 2.01 clock-manager selection backport |
| `0002-bc250-audio.patch` | Stable-tagged upstream Cyan Skillfish DP-audio quirk |
| `bc250-cyan-skillfish-gpu-telemetry.patch` / `-7.2.patch` | Runtime GPU activity export using the published metrics layout |
| `bc250-cyan-skillfish-gfxclk.patch` / `-7.2.patch` | Runtime GFX clock export using a direct SMU query |
| `bc250-gfx1013-attestation.patch` | Read-only loaded-module compute and telemetry-composition identity |
