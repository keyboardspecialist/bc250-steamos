#!/bin/bash
# Build the patched amdgpu.ko against the RUNNING kernel — README runbook
# ("Rebuilding after a SteamOS update") steps 3-8 as code, with every step's
# postcondition asserted. Steps 1-2 stay manual (fetch Valve's source for the
# running kernel, extract the dep packages into deps/); this script verifies
# their results and refuses to continue on any mismatch.
#
#   ./build.sh [--prepare-only] [--allow-missing-symvers]
#              [--acknowledge-dcn201-display-risk] [kernel-tree]
#
# --prepare-only stops after producing an exact external-module Kbuild tree;
# AIC8800 uses this when Valve omitted the matching headers package.
# --allow-missing-symvers is the AIC8800-only fast path. It requires
# --prepare-only and is safe only when CONFIG_MODVERSIONS is disabled.
# Run on the BC-250 itself, as the normal user: the running kernel's
# /proc/config.gz and `uname -r` are the ground truth everything is checked
# against. On success amdgpu.ko.zst here is replaced — but only after the
# fresh module passes the same guards install.sh runs (check-module.sh).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REL=$(uname -r)

die()  { echo "FATAL: $*" >&2; exit 1; }
die_tree_drift() { echo "FATAL: $*" >&2; exit 75; }
step() { echo; echo "==> $*"; }

PREPARE_ONLY=0
ALLOW_MISSING_SYMVERS=0
ACKNOWLEDGE_DCN201_DISPLAY_RISK=0
ARGS=()
for a in "$@"; do
    case "$a" in
        --prepare-only)   PREPARE_ONLY=1 ;;
        --allow-missing-symvers) ALLOW_MISSING_SYMVERS=1 ;;
        --acknowledge-dcn201-display-risk) ACKNOWLEDGE_DCN201_DISPLAY_RISK=1 ;;
        *)                ARGS+=("$a") ;;
    esac
done
[ "${#ARGS[@]}" -le 1 ] || die "usage: $0 [--prepare-only] [--allow-missing-symvers] [--acknowledge-dcn201-display-risk] [kernel-tree]"
[ "$ALLOW_MISSING_SYMVERS" = 0 ] || [ "$PREPARE_ONLY" = 1 ] \
    || die "--allow-missing-symvers requires --prepare-only"
TREE_ARG=${ARGS[0]:-$HERE/valve-kernel}
TREE=$(cd "$TREE_ARG" 2>/dev/null && pwd) || die "kernel tree not found: $TREE_ARG"

step "preflight"
[ -r /proc/config.gz ] || die "no /proc/config.gz — run this on the BC-250, not a dev machine"
[ "$(id -u)" != 0 ] || die "build as the normal user; privileged prerequisite and install steps use sudo"
"$HERE/ensure-build-prereqs.sh"
grep -q '^VERSION' "$TREE/Makefile" 2>/dev/null || die "$TREE is not a kernel tree"

# sha embedded in the running release, e.g. ...-g57ac0765fe0d
case "$REL" in
    *-g*) SHA=${REL##*-g} ;;
    *)    die "cannot find -g<sha> suffix in '$REL'" ;;
esac

# The tree's .git may be live or parked (README step 5b). Find it to verify
# the checked-out commit matches the running kernel — the benign-looking
# mismatch here is what turns into a vermagic reject at boot.
PARKED=$TREE-dot-git
[ -d "$TREE/.git" ] && [ -d "$PARKED" ] && die "both $TREE/.git and $PARKED exist — resolve by hand first"
if   [ -d "$TREE/.git" ]; then GITDIR=$TREE/.git
elif [ -d "$PARKED" ];    then GITDIR=$PARKED
else die "no .git for $TREE (live or parked at $PARKED) — need it to verify the checked-out commit"
fi
FULLSHA=$(git --git-dir="$GITDIR" rev-parse HEAD)
[[ "$FULLSHA" == "$SHA"* ]] || die "tree is at $FULLSHA but running kernel is -g$SHA — fetch and check out the matching source (runbook step 1)"
echo "tree commit matches running kernel: $SHA"

step "build environment (runbook step 3)"
# build-env.sh fails loudly if pahole/bc are missing — pahole invisible to
# Kconfig means BTF and with it CONFIG_SCHED_CLASS_EXT get dropped SILENTLY.
# shellcheck source=bc250-audio-fix/build-env.sh
source "$HERE/build-env.sh"
# Ambient cross-build or output-directory settings would silently prepare a
# tree that differs from the native running kernel.
unset LOCALVERSION KERNELRELEASE KBUILD_OUTPUT ARCH SRCARCH CROSS_COMPILE LLVM LLVM_IAS KCONFIG_CONFIG

step "park .git so setlocalversion can't append -dirty (runbook step 5b)"
if [ -d "$TREE/.git" ]; then
    mv "$TREE/.git" "$PARKED"
    echo "parked $TREE/.git -> $PARKED"
else
    echo "already parked: $PARKED"
fi
echo "-g$SHA" > "$TREE/localversion.30-scm"

FULL_BUILD_REQUIRED=$TREE/.bc250-full-build-required
FULL_BUILD_STAMP=$TREE/.bc250-full-build-stamp
FULL_BUILD_PROGRESS=$TREE/.bc250-full-build-in-progress
if [ -f "$FULL_BUILD_REQUIRED" ]; then
    if ! git --git-dir="$GITDIR" --work-tree="$TREE" diff --quiet HEAD -- . \
        && [ "$TREE" != "$HERE/valve-kernel" ] \
        && [ ! -f "$TREE/.bc250-managed-tree" ]; then
        die "$TREE has tracked changes and is not a toolkit-managed tree; refusing to discard them for the full build"
    fi
    git --git-dir="$GITDIR" --work-tree="$TREE" checkout -qf "$FULLSHA"
fi

cd "$TREE"
BASE=$(make -s kernelversion)
[[ "$REL" == "$BASE"* ]] || die "running kernel '$REL' does not start with tree version '$BASE' — wrong source tree"
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
KBUILD_TREE=$TREE
MODULE_DIR=drivers/gpu/drm/amd/amdgpu
zcat /proc/config.gz > "$OUT/running.config"
RUST_CONFIGURED=0
if grep -qx 'CONFIG_RUST=y' "$OUT/running.config"; then
    RUST_CONFIGURED=1
fi

if [ "$PREPARE_ONLY" = 0 ] && [ ! -f "$FULL_BUILD_REQUIRED" ] \
    && [[ "$BASE" == 7.3.* || ( "$BASE" == 7.2.* && "$RUST_CONFIGURED" = 1 ) ]]; then
    # Recent Valve kernels enable Rust. Re-running olddefconfig without its
    # Rust toolchain drops running-kernel options. Use the exact preconfigured
    # Valve headers for the C module build instead of regenerating its ABI.
    step "prepare exact Valve Kbuild headers"
    [[ "$REL" =~ ^(.+)-([^-]+)-neptune-([0-9]+)-g[0-9a-f]+$ ]] \
        || die "cannot derive headers package for $REL"
    PKGVER=${BASH_REMATCH[1]//-/.}
    HDRPKG=linux-neptune-${BASH_REMATCH[3]}-headers-$PKGVER-${BASH_REMATCH[2]}-x86_64.pkg.tar.zst
    MEMBER=usr/lib/modules/$REL/build
    [ -f "$HERE/$HDRPKG" ] || die "missing $HDRPKG — run fetch-sources.sh first"
    tar --zstd -xf "$HERE/$HDRPKG" -C "$OUT" "$MEMBER" \
        || die "could not extract exact Kbuild headers from $HDRPKG"
    KBUILD_TREE=$OUT/$MEMBER
    [ "$(cat "$KBUILD_TREE/include/config/kernel.release")" = "$REL" ] \
        || die "headers target a different kernel release"
    cmp -s "$OUT/running.config" "$KBUILD_TREE/.config" \
        || die "headers configuration differs from the running kernel"
    cmp -s Module.symvers "$KBUILD_TREE/Module.symvers" \
        || die "headers Module.symvers differs from the fetched symbol table"
    # AMDGPU's trace headers refer to drivers/gpu/drm/amd relative to
    # include/trace/define_trace.h. Supply the matching patched source there.
    mv "$KBUILD_TREE/drivers/gpu/drm/amd" "$OUT/amd-header-skeleton"
    ln -s "$TREE/drivers/gpu/drm/amd" "$KBUILD_TREE/drivers/gpu/drm/amd"
    MODULE_DIR=$TREE/$MODULE_DIR
    echo "Exact kernel release, config and symbol table verified: $REL"
else
    if [ "$RUST_CONFIGURED" = 1 ]; then
        step "restore Rust build prerequisites"
        "$HERE/ensure-build-prereqs.sh" --rust
        make rustavailable \
            || die "Rust toolchain cannot build the running kernel configuration"
    fi
    step "configure from the running kernel (runbook step 4)"
    step "apply host-tool compatibility patches"
    LIBBPF_PATCH=$HERE/bc250-libbpf-c23-const.patch
    if patch -p1 -R --dry-run -s -f < "$LIBBPF_PATCH" >/dev/null 2>&1; then
        echo "libbpf C23 compatibility fix already upstream or applied; no backport needed"
    elif patch -p1 --dry-run -s -f < "$LIBBPF_PATCH" >/dev/null 2>&1; then
        patch -p1 -s < "$LIBBPF_PATCH"
        echo "libbpf C23 const-correctness patch applied"
    else
        die_tree_drift "libbpf C23 const-correctness patch neither applies nor reverses cleanly — tree has drifted"
    fi

    cp "$OUT/running.config" .config.running
    cp .config.running .config
    make olddefconfig
    grep -q '^CONFIG_SCHED_CLASS_EXT=y' .config \
        || die "CONFIG_SCHED_CLASS_EXT lost in olddefconfig — pahole/BTF problem (see README): refusing to build an ABI-incompatible module"
    if [ "$RUST_CONFIGURED" = 1 ]; then
        grep -qx 'CONFIG_RUST=y' .config \
            || die "CONFIG_RUST lost in olddefconfig — refusing to build an ABI-incompatible module"
    fi
    echo "CONFIG_SCHED_CLASS_EXT=y survived olddefconfig"

    step "pin the release string (runbook step 5a)"
    MIDDLE=${REL#"$BASE"}       # e.g. -1-neptune-616-g<sha>
    MIDDLE=${MIDDLE%-g"$SHA"}   # e.g. -1-neptune-616
    rm -f localversion.10-pkgrel localversion.20-pkgname
    if [[ "$MIDDLE" == *-neptune-616 ]]; then
        # match the Arch packaging's file split (cosmetic — setlocalversion just
        # concatenates localversion* in lexical order)
        echo "${MIDDLE%-neptune-616}" > localversion.10-pkgrel
        echo "-neptune-616"           > localversion.20-pkgname
    elif [ -n "$MIDDLE" ]; then
        echo "$MIDDLE" > localversion.10-pkgrel
    fi
    KREL=$(make -s kernelrelease)
    [ "$KREL" = "$REL" ] || die "kernelrelease '$KREL' != running '$REL' — localversion pinning failed"
    echo "kernelrelease matches: $KREL"

    if [ -f "$FULL_BUILD_REQUIRED" ] || [ "$RUST_CONFIGURED" = 1 ]; then
        CONFIG_DRIFT=$(scripts/diffconfig .config.running .config) \
            || die "could not compare the running and prepared kernel configs"
        [ -z "$CONFIG_DRIFT" ] \
            || die "olddefconfig changed the running kernel configuration; refusing an ABI-uncertain source build: $CONFIG_DRIFT"
    fi
    rm -f .config.running
    CONFIG_HASH=$(sha256sum .config | awk '{print $1}')
    FINGERPRINT=$(printf '%s\n%s\n%s\n' "$REL" "$FULLSHA" "$CONFIG_HASH")
fi

step "Module.symvers (runbook step 6)"
verify_symvers() {
    [ -s Module.symvers ] || return 1
    awk -F '\t' '
        NF >= 4 && $3 == "vmlinux" { builtin=1 }
        NF >= 4 && $3 != "vmlinux" { modular=1 }
        END { exit !(builtin && modular) }
    ' Module.symvers
}

if [ -f "$FULL_BUILD_REQUIRED" ]; then
    CACHED=
    if [ -s "$FULL_BUILD_STAMP" ] \
        && [ "$(cat "$FULL_BUILD_STAMP")" = "$FINGERPRINT" ] \
        && verify_symvers; then
        CACHED=1
        echo "reusing full-build Module.symvers for $REL"
    fi

    if [ -z "$CACHED" ] \
        && [ "$PREPARE_ONLY" = 1 ] \
        && [ "$ALLOW_MISSING_SYMVERS" = 1 ] \
        && grep -qx '# CONFIG_MODVERSIONS is not set' .config; then
        rm -f Module.symvers "$FULL_BUILD_STAMP"
        SYMVERS_OPTIONAL=1
        echo "exact headers are unavailable; preparing the Wi-Fi Kbuild tree without Module.symvers"
        echo "AIC8800 will defer exported-symbol checks to the running kernel"
    elif [ -z "$CACHED" ]; then
        for tool in make gcc ld ar nm objcopy objdump strip perl python3 cpio flex bison msgfmt; do
            command -v "$tool" >/dev/null || die "$tool is required for the full kernel-build fallback"
        done

        MIN_GB=${FULL_BUILD_MIN_FREE_GB:-40}
        [[ "$MIN_GB" =~ ^[0-9]+$ ]] || die "FULL_BUILD_MIN_FREE_GB must be a non-negative integer"
        FREE_KB=$(df -Pk "$TREE" | awk 'NR == 2 { print $4 }')
        [ -n "$FREE_KB" ] || die "could not determine free space for $TREE"
        [ "$FREE_KB" -ge "$((MIN_GB * 1024 * 1024))" ] \
            || die "full kernel build needs about ${MIN_GB} GiB free (override with FULL_BUILD_MIN_FREE_GB)"

        JOBS=${FULL_BUILD_JOBS:-$(nproc)}
        [[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || die "FULL_BUILD_JOBS must be a positive integer"
        if [ -z "${FULL_BUILD_JOBS:-}" ] && [ "$JOBS" -gt 8 ]; then
            JOBS=8
        fi

        if [ -s "$FULL_BUILD_PROGRESS" ] \
            && [ "$(cat "$FULL_BUILD_PROGRESS")" = "$FINGERPRINT" ]; then
            echo "resuming the interrupted full kernel build"
        else
            make clean
            printf '%s' "$FINGERPRINT" > "$FULL_BUILD_PROGRESS"
        fi

        echo "WARNING: exact headers are unavailable; building the complete kernel."
        echo "         This can take hours and use tens of GiB (jobs: $JOBS)."
        make -j"$JOBS" all
        verify_symvers || die "full build did not produce a complete Module.symvers"
        [ "$(cat include/config/kernel.release)" = "$REL" ] \
            || die "full build generated the wrong kernel release"

        cp Module.symvers .bc250-Module.symvers.saved
        make clean
        mv .bc250-Module.symvers.saved Module.symvers
        printf '%s' "$FINGERPRINT" > "$FULL_BUILD_STAMP"
        rm -f "$FULL_BUILD_PROGRESS"
        echo "generated Module.symvers from the exact source"
    fi
fi

if [ -s Module.symvers ]; then
    echo "Module.symvers present ($(wc -l < Module.symvers | tr -d ' ') symbols)"
elif [ "${SYMVERS_OPTIONAL:-0}" = 1 ]; then
    echo "Module.symvers intentionally omitted for Wi-Fi"
else
    die "Module.symvers missing from tree root — the headers package is unavailable and no full-build fallback was requested"
fi

if [ "$PREPARE_ONLY" = 1 ]; then
    step "modules_prepare + config re-verify"
    make -j"$(nproc)" modules_prepare
    grep -q '^#define CONFIG_SCHED_CLASS_EXT 1' include/generated/autoconf.h \
        || die "CONFIG_SCHED_CLASS_EXT missing from autoconf.h after modules_prepare"
    grep -qF "\"$REL\"" include/generated/utsrelease.h \
        || die "utsrelease.h does not carry $REL"
    if [ "${SYMVERS_OPTIONAL:-0}" = 1 ]; then
        grep -qx '# CONFIG_MODVERSIONS is not set' .config \
            || die "CONFIG_MODVERSIONS changed during modules_prepare"
        ! grep -q '^CONFIG_MODVERSIONS=' include/config/auto.conf \
            || die "CONFIG_MODVERSIONS unexpectedly enabled during modules_prepare"
    fi
    echo "prepared exact Kbuild tree: $TREE"
    exit 0
fi

step "select kernel patch variants (runbook step 7)"
# SteamOS 3.8.x needs the DCN 2.01 clock-manager selection backport. Kernel
# 6.18 needs only the stable-tagged Cyan Skillfish DP-audio quirk. Valve's 7.2/7.3
# tree needs neither audio fix, but retains the 6.18 KFD API and needs metrics
# patches with context adjusted for its refactored feature table. Experimental
# DCN201 DSC/PCON support is included only after an explicit risk acknowledgement.
PCON_PATCH=
DSC_PATCH=
EIGHT_CORE_PATCH=
DISPLAY_COMPOSITION=stable
case "$BASE" in
    6.16.*)
        CLOCK_PATCH=$HERE/bc250-dp-audio-clock-6.16.patch
        AUDIO_PATCH=$HERE/0002-bc250-audio.patch
        METRICS_PATCH=$HERE/bc250-cyan-skillfish-gpu-telemetry.patch
        GFXCLK_PATCH=$HERE/bc250-cyan-skillfish-gfxclk.patch
        EIGHT_CORE_PATCH=$HERE/bc250-cyan-skillfish-8core-metrics-6.16.patch
        KFD_RUNLIST_PATCH=$HERE/bc250-kfd-flush-by-runlist-6.16.patch
        ;;
    6.18.*)
        CLOCK_PATCH=
        AUDIO_PATCH=$HERE/0002-bc250-audio.patch
        METRICS_PATCH=$HERE/bc250-cyan-skillfish-gpu-telemetry.patch
        GFXCLK_PATCH=$HERE/bc250-cyan-skillfish-gfxclk.patch
        EIGHT_CORE_PATCH=$HERE/bc250-cyan-skillfish-8core-metrics-6.18.patch
        KFD_RUNLIST_PATCH=$HERE/bc250-kfd-flush-by-runlist-6.18.patch
        ;;
    7.2.*|7.3.*)
        CLOCK_PATCH=
        AUDIO_PATCH=
        METRICS_PATCH=$HERE/bc250-cyan-skillfish-gpu-telemetry-7.2.patch
        GFXCLK_PATCH=$HERE/bc250-cyan-skillfish-gfxclk-7.2.patch
        EIGHT_CORE_PATCH=$HERE/bc250-cyan-skillfish-8core-metrics.patch
        KFD_RUNLIST_PATCH=$HERE/bc250-kfd-flush-by-runlist-6.18.patch
        if [ "$ACKNOWLEDGE_DCN201_DISPLAY_RISK" = 1 ]; then
            PCON_PATCH=$HERE/bc250-dcn201-pcon-hdmi21.patch
            DSC_PATCH=$HERE/bc250-dcn201-dsc-enable.patch
            DISPLAY_COMPOSITION=dcn201-display-unstable
        fi
        ;;
    *)      die "no AMDGPU patch variant for kernel $BASE — check which fixes are already upstream, then add a case above" ;;
esac

step "apply display/audio clock patches (runbook step 7)"
DCN201_CLK_MGR=drivers/gpu/drm/amd/display/dc/clk_mgr/dcn201/dcn201_clk_mgr.c
if [ "$(grep -c 'clk_mgr->dprefclk_ss_percentage = 0;' "$DCN201_CLK_MGR")" -gt 1 ] \
   || [ "$(grep -c 'clk_mgr->ss_on_dprefclk = false;' "$DCN201_CLK_MGR")" -gt 1 ]; then
    die_tree_drift "superseded blanket DPREF spread-spectrum override is still applied; clean the tree before rebuilding"
fi

if [ -n "$CLOCK_PATCH" ]; then
    echo "kernel $BASE -> $(basename "$CLOCK_PATCH")"
    if patch -p1 -R --dry-run -s -f < "$CLOCK_PATCH" >/dev/null 2>&1; then
        echo "display clock patch already applied"
    elif patch -p1 --dry-run -s -f < "$CLOCK_PATCH" >/dev/null 2>&1; then
        patch -p1 -s < "$CLOCK_PATCH"
        echo "display clock patch applied"
    else
        die_tree_drift "display clock patch neither applies nor reverses cleanly — tree has drifted"
    fi
fi

if [ -n "$AUDIO_PATCH" ]; then
    if patch -p1 -R --dry-run -s -f < "$AUDIO_PATCH" >/dev/null 2>&1; then
        echo "upstream DP-audio patch already applied"
    elif patch -p1 --dry-run -s -f < "$AUDIO_PATCH" >/dev/null 2>&1; then
        patch -p1 -s < "$AUDIO_PATCH"
        echo "upstream DP-audio patch applied"
    else
        die_tree_drift "upstream DP-audio patch neither applies nor reverses cleanly — tree has drifted"
    fi
else
    echo "kernel $BASE needs no display/audio clock patches"
fi

step "apply Cyan Skillfish GPU metrics patches"

TELEMETRY_REVISION=smu-8core-metrics-r1
METRICS_SOURCE=drivers/gpu/drm/amd/pm/swsmu/smu11/cyan_skillfish_ppt.c
EIGHT_CORE_ALREADY=0

if grep -qF "module_param(bc250_8core_metrics, bool, 0644)" "$METRICS_SOURCE"; then
    patch -p1 -R --dry-run --fuzz=0 -s -f < "$EIGHT_CORE_PATCH" >/dev/null 2>&1 \
        || die_tree_drift "eight-core metrics support is present but does not match the toolkit patch"
    EIGHT_CORE_ALREADY=1
fi

case "$BASE" in
    6.16.*)
        TELEMETRY_SOURCE_SHA=ab86a4598bf907c6963c0a9b4c43f7a50727ce11993833a0b307d9ae0ae0e017
        GFXCLK_SOURCE_SHA=572014e03cff22fb57f21121e8e8722f11d3d99822ee86e60fbfe50ed6e76f30
        SCLK_SOURCE_SHA=9e6dfc7e46177925a6492bd72baf4c1de80146036eee63ebf3a0f8703bef4006
        ;;
    6.18.*)
        TELEMETRY_SOURCE_SHA=014893afe640644c17bdab24737a35207a18666ae20bbfa7aa42188948b49c6b
        GFXCLK_SOURCE_SHA=ceea0e99e1439077dde4abe28308c0191ef6ccf43ec3eb5663a7762c830ab4c4
        SCLK_SOURCE_SHA=4eb9a1e6b0647a4afaa405e95ee8f7df87cb09fffe13da9ca539261bc19afc7c
        ;;
    7.2.*|7.3.*)
        TELEMETRY_SOURCE_SHA=75ed9922d4f7358f19ea685e85ab1840a7cfa60d2c0fa57008f40bda3a5cc186
        GFXCLK_SOURCE_SHA=6d9acefc8ce3cd29d358618bc791449ce76eddac1b6cd0dad309bb7a2977120f
        SCLK_SOURCE_SHA=30aa04491228eec97d4c9e0811342fb754ee4991a432fc527bf819bc25be8255
        ;;
esac

METRICS_SOURCE_SHA=$(sha256sum "$METRICS_SOURCE" | cut -d' ' -f1)
if [ "$EIGHT_CORE_ALREADY" = 1 ]; then
    echo "GPU telemetry patch already applied"
elif [ "$METRICS_SOURCE_SHA" = "$TELEMETRY_SOURCE_SHA" ] \
   || [ "$METRICS_SOURCE_SHA" = "$GFXCLK_SOURCE_SHA" ] \
   || [ "$METRICS_SOURCE_SHA" = "$SCLK_SOURCE_SHA" ]; then
    echo "GPU telemetry patch already applied"
elif patch -p1 --dry-run -s -f < "$METRICS_PATCH" >/dev/null 2>&1; then
    patch -p1 -s < "$METRICS_PATCH"
    echo "GPU telemetry patch applied"
else
    die_tree_drift "GPU telemetry patch neither applies nor reverses cleanly — tree has drifted"
fi

METRICS_SOURCE_SHA=$(sha256sum "$METRICS_SOURCE" | cut -d' ' -f1)
if [ "$EIGHT_CORE_ALREADY" = 1 ]; then
    echo "GPU clock query patch already applied"
elif [ "$METRICS_SOURCE_SHA" = "$GFXCLK_SOURCE_SHA" ] \
   || [ "$METRICS_SOURCE_SHA" = "$SCLK_SOURCE_SHA" ]; then
    echo "GPU clock query patch already applied"
elif patch -p1 --dry-run -s -f < "$GFXCLK_PATCH" >/dev/null 2>&1; then
    patch -p1 -s < "$GFXCLK_PATCH"
    echo "GPU clock query patch applied"
else
    die_tree_drift "GPU clock query patch neither applies nor reverses cleanly — tree has drifted"
fi

SCLK_PATCH=$HERE/bc250-cyan-skillfish-sclk-range.patch
METRICS_SOURCE_SHA=$(sha256sum "$METRICS_SOURCE" | cut -d' ' -f1)
if [ "$EIGHT_CORE_ALREADY" = 1 ]; then
    echo "Cyan Skillfish SCLK range patch already applied"
elif [ "$METRICS_SOURCE_SHA" = "$SCLK_SOURCE_SHA" ]; then
    echo "Cyan Skillfish SCLK range patch already applied"
elif patch -p1 --dry-run -s -f < "$SCLK_PATCH" >/dev/null 2>&1; then
    patch -p1 -s < "$SCLK_PATCH"
    echo "Cyan Skillfish SCLK range widened to 350-2230 MHz"
else
    die_tree_drift "Cyan Skillfish SCLK range patch neither applies nor reverses cleanly — tree has drifted"
fi

if [ "$EIGHT_CORE_ALREADY" = 0 ]; then
    METRICS_SOURCE_SHA=$(sha256sum "$METRICS_SOURCE" | cut -d' ' -f1)
    [ "$METRICS_SOURCE_SHA" = "$SCLK_SOURCE_SHA" ] \
        || die "Cyan Skillfish metrics source does not match the expected pre-eight-core composition"
    patch -p1 --dry-run --fuzz=0 -s -f < "$EIGHT_CORE_PATCH" >/dev/null 2>&1 \
        || die_tree_drift "eight-core metrics patch does not apply with zero fuzz"
    patch -p1 --fuzz=0 -s < "$EIGHT_CORE_PATCH"
    echo "BC-250 eight-core SMU metrics ABI support applied"
fi

patch -p1 -R --dry-run --fuzz=0 -s -f < "$EIGHT_CORE_PATCH" >/dev/null 2>&1 \
    || die "Cyan Skillfish eight-core metrics source failed final verification"
grep -qF "static_assert(sizeof(SmuMetrics_8core_t) == 0x11c)" \
    drivers/gpu/drm/amd/pm/swsmu/inc/pmfw_if/smu11_driver_if_cyan_skillfish.h \
    || die "Cyan Skillfish eight-core metrics ABI assertions are missing"

step "apply AMDGPU TTM cleanup guard"
TTM_PATCH=$HERE/bc250-amdgpu-ttm-null-page-guard.patch
TTM_SOURCE=drivers/gpu/drm/amd/amdgpu/amdgpu_ttm.c
if grep -qF "Partial TTM population can leave NULL entries" "$TTM_SOURCE"; then
    echo "AMDGPU TTM NULL-page guard already applied"
elif patch -p1 --dry-run -s -f < "$TTM_PATCH" >/dev/null 2>&1; then
    patch -p1 -s < "$TTM_PATCH"
    rm -f "$TTM_SOURCE.orig"
    echo "AMDGPU TTM NULL-page guard applied"
else
    die_tree_drift "AMDGPU TTM NULL-page guard neither applies nor is present — tree has drifted"
fi

step "apply GFX1013 compute-queue lifecycle patches"
GFX1013_UPSTREAM=https://raw.githubusercontent.com/DryhoppedIPA/bc250-gfx1013-fix
GFX1013_COMMIT=d3e6dc062c34d2523db0abe5741d1f5b0dea00d9
GFX1013_CACHE=$HERE/downloads/gfx1013-$GFX1013_COMMIT
mkdir -p "$GFX1013_CACHE"
[ ! -L "$GFX1013_CACHE" ] || die "refusing symlinked GFX1013 patch cache: $GFX1013_CACHE"

fetch_gfx1013_patch() {
    local name=$1 expected=$2 remote=${3:-patches/kernel/v33/$1}
    local target=$GFX1013_CACHE/$1 actual tmp
    if [ -f "$target" ] && [ ! -L "$target" ]; then
        actual=$(sha256sum "$target" | awk '{print $1}')
        [ "$actual" = "$expected" ] && return
    fi
    tmp=$(mktemp "$GFX1013_CACHE/.${name}.XXXXXX")
    curl --retry 3 --retry-all-errors -fsSL \
        "$GFX1013_UPSTREAM/$GFX1013_COMMIT/$remote" -o "$tmp" \
        || { rm -f "$tmp"; die "could not fetch GFX1013 patch $name"; }
    actual=$(sha256sum "$tmp" | awk '{print $1}')
    [ "$actual" = "$expected" ] \
        || { rm -f "$tmp"; die "checksum mismatch for GFX1013 patch $name"; }
    chmod 0644 "$tmp"
    mv -f "$tmp" "$target"
}

apply_gfx1013_patch() {
    local name=$1 label=$2 marker=$3 source_file=$4 patch_file=$GFX1013_CACHE/$1
    if grep -qF "$marker" "$source_file"; then
        echo "$label already applied"
    elif patch -p1 --dry-run -s -f < "$patch_file" >/dev/null 2>&1; then
        patch -p1 -s < "$patch_file"
        rm -f "$source_file.orig"
        echo "$label applied"
    else
        die_tree_drift "$label neither applies nor reverses cleanly — tree has drifted"
    fi
}

fetch_gfx1013_patch upstream-MIT-LICENSE \
    ddf5d9be5c762bcc5237e36235a1c5f00be521cfc92d8c264dfcce392e2c1313 LICENSE
fetch_gfx1013_patch GPL-2.0-only.txt \
    8780e78a1a737e127f25a65f6d95269bffd36158dc261114de7859b490bfc5aa \
    LICENSES/GPL-2.0-only.txt
fetch_gfx1013_patch upstream-NOTICE.md \
    ccf962b0b8aca2b9a67a2e2081d4edf6a66f8403fdf66a54d08a1ef10367f3eb NOTICE.md
fetch_gfx1013_patch 0001-gfx1013-mmio-pasid-route.patch \
    0f1103241c38c0e81eb453e3c8eecf5b2a60d82ce2b128eef14edff93c3c463b
fetch_gfx1013_patch 0002-gfx1013-compute-gfxoff-guard.patch \
    f44fa410667531a346abc4f45f2886c268b06136b351a10d1cf4581090878bc1
fetch_gfx1013_patch 0003-gfx1013-scoped-pasid-type0.patch \
    64751ed16e09ae4e4248bfbf7a59c3219be26411faea210e53129dc2df7830e3
apply_gfx1013_patch 0001-gfx1013-mmio-pasid-route.patch \
    "GFX1013 MMIO PASID routing" "using MMIO PASID TLB flushes" \
    drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c
apply_gfx1013_patch 0002-gfx1013-compute-gfxoff-guard.patch \
    "GFX1013 compute GFXOFF guard" "GFX1013 COMPUTE_GFXOFF_GUARD" \
    drivers/gpu/drm/amd/amdgpu/amdgpu_amdkfd.c
apply_gfx1013_patch 0003-gfx1013-scoped-pasid-type0.patch \
    "GFX1013 scoped PASID invalidation" "PASID-only CPU type-0 invalidation" \
    drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c
AMDGPU_DRV=drivers/gpu/drm/amd/amdgpu/amdgpu_drv.c
if grep -qF "bc250_gfx1013_fix" "$AMDGPU_DRV" \
   && grep -qF 'static char bc250_amdgpu_revision[] = "smu-8core-metrics-r1";' "$AMDGPU_DRV"; then
    echo "GFX1013 loaded-module attestation already applied"
elif grep -qF "bc250_gfx1013_fix" "$AMDGPU_DRV" \
     && grep -qF 'static char bc250_amdgpu_revision[] = "legacy-telemetry-r1";' "$AMDGPU_DRV"; then
    sed -i 's/"legacy-telemetry-r1"/"smu-8core-metrics-r1"/' "$AMDGPU_DRV"
    echo "GFX1013 loaded-module attestation upgraded for eight-core metrics"
elif patch -p1 --dry-run -s -f < "$HERE/bc250-gfx1013-attestation.patch" >/dev/null 2>&1; then
    patch -p1 -s < "$HERE/bc250-gfx1013-attestation.patch"
    rm -f "$AMDGPU_DRV.orig"
    echo "GFX1013 loaded-module attestation applied"
else
    die_tree_drift "GFX1013 loaded-module attestation neither applies nor is present — tree has drifted"
fi
grep -qF "using MMIO PASID TLB flushes" drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c \
    && grep -qF "GFX1013 COMPUTE_GFXOFF_GUARD" drivers/gpu/drm/amd/amdgpu/amdgpu_amdkfd.c \
    && grep -qF "PASID-only CPU type-0 invalidation" drivers/gpu/drm/amd/amdgpu/gmc_v10_0.c \
    && grep -qF "bc250_gfx1013_fix" "$AMDGPU_DRV" \
    && grep -qF 'static char bc250_amdgpu_revision[] = "smu-8core-metrics-r1";' "$AMDGPU_DRV" \
    || die "GFX1013 compute-queue patch postcondition failed"

KFD_DQM=drivers/gpu/drm/amd/amdkfd/kfd_device_queue_manager.c
KFD_CHARDEV=drivers/gpu/drm/amd/amdkfd/kfd_chardev.c
KFD_DQM_HEADER=drivers/gpu/drm/amd/amdkfd/kfd_device_queue_manager.h
if grep -qF "module_param(bc250_flush_by_runlist" "$KFD_DQM" \
    && grep -qF "kfd_bc250_flush_tlb_by_runlist(peer_pdd->dev)" "$KFD_CHARDEV" \
    && grep -qF "int kfd_bc250_flush_tlb_by_runlist" "$KFD_DQM_HEADER"; then
    echo "BC-250 KFD runlist TLB-flush workaround already applied"
elif grep -qF "kfd_bc250_flush_tlb_by_runlist" \
    "$KFD_DQM" "$KFD_CHARDEV" "$KFD_DQM_HEADER"; then
    die_tree_drift "BC-250 KFD runlist TLB-flush patch is only partially applied"
elif patch -p1 --fuzz=0 --dry-run -s -f < "$KFD_RUNLIST_PATCH" >/dev/null 2>&1; then
    patch -p1 --fuzz=0 -s < "$KFD_RUNLIST_PATCH"
    rm -f drivers/gpu/drm/amd/amdkfd/{kfd_chardev.c,kfd_device_queue_manager.c,kfd_device_queue_manager.h}.orig
    echo "BC-250 KFD runlist TLB-flush workaround applied (disabled by default)"
else
    die_tree_drift "BC-250 KFD runlist TLB-flush patch does not apply exactly — tree has drifted"
fi
grep -qF "module_param(bc250_flush_by_runlist" "$KFD_DQM" \
    && grep -qF "kfd_bc250_flush_tlb_by_runlist(peer_pdd->dev)" "$KFD_CHARDEV" \
    && grep -qF "int kfd_bc250_flush_tlb_by_runlist" "$KFD_DQM_HEADER" \
    || die "BC-250 KFD runlist TLB-flush patch postcondition failed"

step "apply BC-250 live VM flush op (opt-in, kernel 7.2)"
# Port of MastaG's linux-cachyos-bc250 0036 + 0038 (AMDGPU_VM_OP_BC250_FLUSH):
# lets KytyPS5-Native make page-table updates visible to GPU work already
# running instead of ending its command chains. Inert unless userspace calls
# the op; amdgpu.bc250_vm_flush=0 refuses it. Off unless BC250_LIVE_VM_FLUSH=1.
LIVE_FLUSH_PATCH=$HERE/bc250-amdgpu-live-vm-flush-7.2.patch
LIVE_FLUSH_GMC=drivers/gpu/drm/amd/amdgpu/amdgpu_gmc.h
LIVE_FLUSH_PRESENT=0
grep -qF "bc250_flush_vmid" "$LIVE_FLUSH_GMC" && LIVE_FLUSH_PRESENT=1
if [ "${BC250_LIVE_VM_FLUSH:-0}" != 1 ]; then
    if [ "$LIVE_FLUSH_PRESENT" = 1 ]; then
        patch -p1 -R --fuzz=0 --dry-run -s -f < "$LIVE_FLUSH_PATCH" >/dev/null 2>&1 \
            || die_tree_drift "BC-250 live VM flush patch is present but cannot be reverted cleanly"
        patch -p1 -R --fuzz=0 -s < "$LIVE_FLUSH_PATCH"
        echo "BC-250 live VM flush op removed (not selected)"
    else
        echo "BC-250 live VM flush op not selected (BC250_LIVE_VM_FLUSH=1 builds it)"
    fi
elif [[ "$BASE" != 7.2.* ]]; then
    die "BC250_LIVE_VM_FLUSH=1 is only ported to kernel 7.2 (this tree: $BASE)"
elif [ "$LIVE_FLUSH_PRESENT" = 1 ]; then
    echo "BC-250 live VM flush op already applied"
elif patch -p1 --fuzz=0 --dry-run -s -f < "$LIVE_FLUSH_PATCH" >/dev/null 2>&1; then
    patch -p1 --fuzz=0 -s < "$LIVE_FLUSH_PATCH"
    echo "BC-250 live VM flush op applied (amdgpu.bc250_vm_flush, default 2)"
else
    die_tree_drift "BC-250 live VM flush patch does not apply exactly — tree has drifted"
fi
rm -f drivers/gpu/drm/amd/amdgpu/{amdgpu_gmc.h,amdgpu_vm.c,amdgpu_vm.h,amdgpu_vm_sdma.c,gmc_v10_0.c}.orig \
    include/uapi/drm/amdgpu_drm.h.orig

step "apply DCN201 DP-HDMI 2.1 PCON support"
PCON_SOURCE=drivers/gpu/drm/amd/display/dc/resource/dcn201/dcn201_resource.c
if [ -n "$PCON_PATCH" ]; then
    if grep -qF 'dp_hdmi21_pcon_support = true' "$PCON_SOURCE"; then
        echo "DCN201 DP-HDMI 2.1 PCON support already enabled"
    elif patch -p1 --dry-run -s -f < "$PCON_PATCH" >/dev/null 2>&1; then
        patch -p1 -s < "$PCON_PATCH"
        echo "DCN201 DP-HDMI 2.1 PCON support enabled"
    else
        die_tree_drift "DCN201 PCON HDMI 2.1 patch does not apply"
    fi
elif [[ "$BASE" == 7.2.* || "$BASE" == 7.3.* ]] && grep -qF 'dp_hdmi21_pcon_support = true' "$PCON_SOURCE"; then
    die_tree_drift "DCN201 PCON HDMI 2.1 support is present without --acknowledge-dcn201-display-risk; clean the tree before a stable build"
else
    echo "unstable DCN201 DP-HDMI 2.1 PCON support not selected"
fi

step "apply DCN201 DSC enablement (4K@120Hz via HDMI 2.1 PCON)"
DSC_SOURCE=drivers/gpu/drm/amd/display/dc/resource/dcn201/dcn201_resource.c
if [ -n "$DSC_PATCH" ]; then
    if grep -qF 'dcn20_dsc_create' "$DSC_SOURCE"; then
        echo "DCN201 DSC already enabled"
    elif patch -p1 --dry-run -s -f < "$DSC_PATCH" >/dev/null 2>&1; then
        patch -p1 -s < "$DSC_PATCH"
        echo "DCN201 DSC enabled (4K@120Hz via HDMI 2.1 PCON)"
    else
        die_tree_drift "DCN201 DSC patch does not apply"
    fi
elif [[ "$BASE" == 7.2.* || "$BASE" == 7.3.* ]] && grep -qF 'dcn20_dsc_create' "$DSC_SOURCE"; then
    die_tree_drift "DCN201 DSC support is present without --acknowledge-dcn201-display-risk; clean the tree before a stable build"
else
    echo "unstable DCN201 DSC support not selected"
fi

step "modules_prepare + config re-verify (runbook step 7)"
if [ "$KBUILD_TREE" = "$TREE" ]; then
    make -j"$(nproc)" modules_prepare
fi
grep -q '^#define CONFIG_SCHED_CLASS_EXT 1' "$KBUILD_TREE/include/generated/autoconf.h" \
    || die "CONFIG_SCHED_CLASS_EXT missing from autoconf.h after modules_prepare — syncconfig rewrote the config behind your back; check pahole"
grep -qF "\"$REL\"" "$KBUILD_TREE/include/generated/utsrelease.h" \
    || die "utsrelease.h does not carry $REL — vermagic would be wrong"
echo "autoconf.h and utsrelease.h verified"

step "build amdgpu (runbook step 7)"
# unconditional clean: syncconfig can regenerate auto.conf without touching
# the include/config/ stamp files, so stale objects would NOT rebuild (README)
make -C "$KBUILD_TREE" M="$MODULE_DIR" clean
make -C "$KBUILD_TREE" -j"$(nproc)" M="$MODULE_DIR" modules
KO=drivers/gpu/drm/amd/amdgpu/amdgpu.ko
[ -f "$KO" ] || die "build produced no $KO"

step "package + verify (runbook step 8)"
cp "$KO" "$OUT/amdgpu.ko"
strip --strip-debug "$OUT/amdgpu.ko"
zstd -19 -q -f "$OUT/amdgpu.ko" -o "$OUT/amdgpu.ko.zst"

# Same guards install.sh runs — fail HERE, at build time, not standing at the
# console with steamos-readonly disabled. Build-time is strict: exit 2
# ("could not check") is also fatal.
"$HERE/check-module.sh" "$OUT/amdgpu.ko.zst" "$REL" \
    || die "module failed guard checks — NOT replacing $HERE/amdgpu.ko.zst"

MODULE_SHA=$(sha256sum "$OUT/amdgpu.ko.zst" | awk '{print $1}')
printf '%s %s %s %s\n' "$GFX1013_COMMIT" "$MODULE_SHA" "$DISPLAY_COMPOSITION" "$TELEMETRY_REVISION" > "$OUT/amdgpu.gfx1013.attestation"
mv -f "$OUT/amdgpu.ko.zst" "$HERE/amdgpu.ko.zst"
mv -f "$OUT/amdgpu.gfx1013.attestation" "$HERE/amdgpu.gfx1013.attestation"
echo
echo "OK — $HERE/amdgpu.ko.zst built and verified for $REL."
echo "Next: sudo $HERE/install.sh"
