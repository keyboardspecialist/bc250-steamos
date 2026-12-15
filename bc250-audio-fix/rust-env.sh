# shellcheck shell=bash
# Source this (after build-env.sh) before Kbuild steps that need the kernel
# Rust toolchain. The toolchain lives in rust-deps/ on the /home partition,
# extracted by `fetch-build-deps.sh --rust`; it is never installed into the
# SteamOS rootfs, which is far too small for Rust plus LLVM.
RUST_DEPS="${BC250_RUST_DEPS:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/rust-deps}"
export PATH="$RUST_DEPS/usr/bin:$PATH"
export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:+$LD_LIBRARY_PATH:}$RUST_DEPS/usr/lib"
export LIBCLANG_PATH="$RUST_DEPS/usr/lib"
export RUST_LIB_SRC="$RUST_DEPS/usr/lib/rustlib/src/rust/library"
# Ambient overrides would bypass the verified channel toolchain.
unset RUSTC HOSTRUSTC BINDGEN RUSTFLAGS KRUSTFLAGS RUSTUP_TOOLCHAIN

_bc250_rust_fail() {
    echo "FATAL: $*; run fetch-build-deps.sh --rust to repair the Rust toolchain" >&2
}

for _bc250_tool in rustc bindgen; do
    [ "$(command -v "$_bc250_tool")" = "$RUST_DEPS/usr/bin/$_bc250_tool" ] \
        || { _bc250_rust_fail "$_bc250_tool is not provided by $RUST_DEPS"; return 1; }
done
unset _bc250_tool
rustc --version >/dev/null 2>&1 \
    || { _bc250_rust_fail "rustc cannot run"; return 1; }
[ "$(realpath -e "$(rustc --print sysroot 2>/dev/null)" 2>/dev/null)" \
    = "$(realpath -e "$RUST_DEPS/usr")" ] \
    || { _bc250_rust_fail "rustc does not use its private sysroot"; return 1; }
[ -r "$RUST_LIB_SRC/core/src/lib.rs" ] \
    || { _bc250_rust_fail "rust-src is missing"; return 1; }
# --version alone does not check that bindgen can load libclang and its
# builtin headers.
bindgen /dev/null -- -x c >/dev/null 2>&1 \
    || { _bc250_rust_fail "bindgen cannot load libclang"; return 1; }
# Kbuild links Rust host programs and proc macros; exercise the host linker.
_bc250_rust_tmp=$(mktemp -d)
if ! echo 'fn main() {}' | rustc --edition 2021 -o "$_bc250_rust_tmp/probe" - >/dev/null 2>&1 \
    || ! "$_bc250_rust_tmp/probe"; then
    rm -rf "$_bc250_rust_tmp"
    unset _bc250_rust_tmp
    _bc250_rust_fail "rustc cannot link host programs"
    return 1
fi
rm -rf "$_bc250_rust_tmp"
unset _bc250_rust_tmp
unset -f _bc250_rust_fail
