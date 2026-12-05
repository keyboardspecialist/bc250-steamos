#!/bin/bash
# Restore the host toolchain that SteamOS updates may remove. Kernel-specific
# libraries and headers remain isolated under deps/ by fetch-sources.sh.
set -euo pipefail

RUST_REQUIRED=0
case "${1:-}" in
    --rust) RUST_REQUIRED=1; shift ;;
    "") ;;
    *) echo "Usage: $0 [--rust]" >&2; exit 2 ;;
esac
[ "$#" = 0 ] || { echo "Usage: $0 [--rust]" >&2; exit 2; }

REQUIRED_TOOLS=(
    curl git make gcc ld ar nm objcopy objdump strip patch tar zstd zcat flock
    modinfo
)
REQUIRED_FILES=(
    /usr/include/bfd.h /usr/include/dis-asm.h
)
# Name the concrete toolchain packages as well as base-devel so pacman repairs
# files stripped from packages that may still be recorded as installed.
PACKAGES=(
    base-devel make gcc binutils patch pkgconf git curl tar zstd gzip util-linux
    kmod
)
if [ "$RUST_REQUIRED" = 1 ]; then
    PACKAGES+=(rust rust-src rust-bindgen clang clang-libs)
fi

missing_prerequisites() {
    local tool file sysroot missing=()
    for tool in "${REQUIRED_TOOLS[@]}"; do
        command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
    done
    for file in "${REQUIRED_FILES[@]}"; do
        [ -r "$file" ] || missing+=("$file")
    done
    if [ "$RUST_REQUIRED" = 1 ]; then
        if ! rustc --version >/dev/null 2>&1; then
            missing+=(rustc)
        elif ! sysroot=$(rustc --print sysroot 2>/dev/null) || [ -z "$sysroot" ] \
            || [ ! -r "${RUST_LIB_SRC:-$sysroot/lib/rustlib/src/rust/library}/core/src/lib.rs" ]; then
            missing+=(rust-src)
        fi
        # --version alone does not check that bindgen can load libclang.
        bindgen /dev/null -- -x c >/dev/null 2>&1 || missing+=(bindgen)
    fi
    [ "${#missing[@]}" = 0 ] || printf '%s\n' "${missing[@]}"
}

mapfile -t MISSING < <(missing_prerequisites)
[ "${#MISSING[@]}" -gt 0 ] || exit 0

if [ "$(id -u)" != 0 ]; then
    command -v sudo >/dev/null 2>&1 \
        || { echo "FATAL: missing build prerequisites (${MISSING[*]}) and sudo is unavailable" >&2; exit 1; }
    echo "Missing build prerequisites: ${MISSING[*]}"
    echo "Restoring the SteamOS build toolchain (sudo required)..."
    if [ "$RUST_REQUIRED" = 1 ]; then
        exec sudo "$0" --rust
    fi
    exec sudo "$0"
fi

for tool in steamos-readonly pacman pacman-key; do
    command -v "$tool" >/dev/null 2>&1 \
        || { echo "FATAL: $tool is required to install build prerequisites" >&2; exit 1; }
done

ROOTFS_WAS_READONLY=0
restore_rootfs() {
    local rc=$?
    trap - EXIT
    if [ "$ROOTFS_WAS_READONLY" = 1 ]; then
        steamos-readonly enable || rc=1
    fi
    exit "$rc"
}
trap restore_rootfs EXIT

STATUS=$(steamos-readonly status 2>/dev/null || true)
if [[ "${STATUS,,}" == *enabled* ]]; then
    steamos-readonly disable
    ROOTFS_WAS_READONLY=1
fi

pacman-key --init
pacman-key --populate archlinux holo 2>/dev/null || pacman-key --populate
pacman -Sy --noconfirm "${PACKAGES[@]}"

mapfile -t MISSING < <(missing_prerequisites)
[ "${#MISSING[@]}" = 0 ] \
    || { echo "FATAL: prerequisites are still missing after package installation: ${MISSING[*]}" >&2; exit 1; }

echo "SteamOS build toolchain is ready."
