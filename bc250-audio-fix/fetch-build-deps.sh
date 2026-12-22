#!/bin/bash
# Fetch one coherent, host-channel build environment. Never mix rolling main
# packages into a versioned SteamOS image or overlay a previously extracted set.
set -euo pipefail

#   ./fetch-build-deps.sh          C/Kbuild host tools into deps/
#   ./fetch-build-deps.sh --rust   Kernel Rust toolchain into rust-deps/
#
# Both trees live beside this script on the large /home partition. Nothing is
# installed into the SteamOS rootfs, whose few hundred free MiB cannot hold
# the ~700 MiB Rust/LLVM toolchain.
PROFILE=c
case "${1:-}" in
    -h|--help)
        echo "Usage: $0 [--rust] (optional MIRROR and DEP_REPOS environment overrides)"
        exit 0
        ;;
    --rust) PROFILE=rust ;;
    '') ;;
    *) echo "Usage: $0 [--rust]" >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || { echo "Usage: $0 [--rust]" >&2; exit 2; }

HERE=$(cd "$(dirname "$0")" && pwd)
MIRROR=${MIRROR:-https://steamdeck-packages.steamos.cloud/archlinux-mirror}
if [ "$PROFILE" = rust ]; then
    # rustc and bindgen must be the exact channel builds recorded in the
    # running kernel's CONFIG_RUSTC_VERSION_TEXT/CONFIG_BINDGEN_VERSION_TEXT.
    # clang-libs carries libclang and its builtin headers; llvm-libs is the
    # libLLVM both link against; lld is rustc's default host linker. The clang
    # driver, compiler-rt and cargo's libraries are not needed for Kbuild.
    # Arch split libclang into clang-libs with LLVM 23; older channels such as
    # extra-3.9 (LLVM 22) still ship it inside clang. "a|b" takes the first
    # name the channel provides.
    DEPS=$HERE/rust-deps
    DEP_PKGS=(rust rust-src rust-bindgen 'clang-libs|clang' llvm-libs lld)
    MANIFEST_TAG=bc250-rust-deps-v1
    ENV_SCRIPT=$HERE/rust-env.sh
    ENV_VAR=BC250_RUST_DEPS
    PREFIX=.rust-deps
else
    DEPS=$HERE/deps
    DEP_PKGS=(pahole bc libelf openssl zlib glibc linux-api-headers bison flex cpio gettext perl python)
    MANIFEST_TAG=bc250-build-deps-v1
    ENV_SCRIPT=$HERE/build-env.sh
    ENV_VAR=BC250_BUILD_DEPS
    PREFIX=.deps
fi
die() { echo "FATAL: $*" >&2; exit 1; }
check_env() { (export "$ENV_VAR=$1"; source "$ENV_SCRIPT"); }

if [ -n "${DEP_REPOS:-}" ]; then
    read -r -a REPOS <<< "$DEP_REPOS"
else
    command -v pacman-conf >/dev/null \
        || die "Cannot discover SteamOS repositories; set DEP_REPOS='extra-3.9 core-3.9' for cross-host fetching."
    CONFIGURED=$(pacman-conf --repo-list) || die "Could not read the installed pacman repository configuration"
    mapfile -t REPOS < <(printf '%s\n' "$CONFIGURED" | grep -E '^(extra|core)-[A-Za-z0-9._-]+$' || true)
fi
[ "${#REPOS[@]}" = 2 ] || die "Expected one matching extra/core repository pair; set DEP_REPOS explicitly if needed"
CHANNEL=
EXTRA= CORE=
for repo in "${REPOS[@]}"; do
    [[ "$repo" =~ ^(extra|core)-([A-Za-z0-9._-]+)$ ]] || die "Invalid dependency repository: $repo"
    suffix=${BASH_REMATCH[2]}
    [ -z "$CHANNEL" ] || [ "$CHANNEL" = "$suffix" ] || die "Refusing mixed dependency repository channels"
    CHANNEL=$suffix
    case "$repo" in extra-*) EXTRA=$repo ;; core-*) CORE=$repo ;; esac
done
[ -n "$EXTRA" ] && [ -n "$CORE" ] || die "Both extra and core repositories are required"
REPOS=("$EXTRA" "$CORE")
echo "Build dependency repositories: ${REPOS[*]}"
[ ! -L "$HERE/.build-deps.lock" ] || die "Refusing symlinked dependency lock"
exec 8>"$HERE/.build-deps.lock"
flock 8

[ ! -L "$DEPS" ] || die "Refusing symlinked build dependencies: $DEPS"
if [ -e "$DEPS" ]; then
    [ -d "$DEPS" ] && [ "$(stat -c '%u' "$DEPS")" = "$(id -u)" ] \
        || die "Build dependencies must be a directory owned by the build user: $DEPS"
fi
TMPD=$(mktemp -d "$HERE/$PREFIX-fetch.XXXXXX")
STAGE= PREVIOUS=
cleanup() {
    local rc=$?
    if [ -n "$PREVIOUS" ] && [ ! -e "$DEPS" ]; then
        mv -- "$PREVIOUS" "$DEPS" || rc=1
    fi
    [ -z "$STAGE" ] || rm -rf -- "$STAGE"
    rm -rf -- "$TMPD"
    exit "$rc"
}
trap cleanup EXIT

for repo in "${REPOS[@]}"; do
    curl --retry 3 --retry-all-errors -fsSL -o "$TMPD/$repo.db" \
        "$MIRROR/$repo/os/x86_64/$repo.db" || die "Could not fetch package database for $repo"
    tar -tf "$TMPD/$repo.db" > "$TMPD/$repo.entries" || die "Invalid package database for $repo"
done
field() { awk -v key="%$1%" '$0 == key { getline; print }' "$TMPD/desc"; }
printf '%s\n%s\n%s\n' "$MANIFEST_TAG" "${REPOS[*]}" "$(getconf GNU_LIBC_VERSION)" > "$TMPD/manifest"
for choice in "${DEP_PKGS[@]}"; do
    ENTRY= REPO=
    IFS='|' read -r -a CANDIDATES <<< "$choice"
    for pkg in "${CANDIDATES[@]}"; do
        for repo in "${REPOS[@]}"; do
            ENTRY=$(awk -F/ -v p="$pkg" '$2 == "desc" {
                n=$1; sub(/-[^-]+-[^-]+$/, "", n)
                if (n == p && !found) { print $0; found=1 }
            }' "$TMPD/$repo.entries")
            [ -z "$ENTRY" ] || { REPO=$repo; break; }
        done
        [ -z "$ENTRY" ] || break
    done
    [ -n "$ENTRY" ] || die "Package '${choice//|/ or }' not found in: ${REPOS[*]}"
    tar -xOf "$TMPD/$REPO.db" "$ENTRY" > "$TMPD/desc"
    FILE=$(field FILENAME)
    SHA=$(field SHA256SUM)
    [ "$(field NAME)" = "$pkg" ] || die "Unexpected package metadata for $pkg"
    [[ "$FILE" != */* && "$FILE" == "$pkg"-*-x86_64.pkg.tar.zst && "$SHA" =~ ^[0-9a-f]{64}$ ]] \
        || die "Invalid filename or checksum for $pkg"
    printf '%s %s %s\n' "$REPO" "$FILE" "$SHA" >> "$TMPD/manifest"
done

if [ -f "$DEPS/.bc250-build-deps" ] && [ ! -L "$DEPS/.bc250-build-deps" ] \
    && cmp -s "$TMPD/manifest" "$DEPS/.bc250-build-deps" \
    && check_env "$DEPS"; then
    echo "Build dependencies already match $CHANNEL and pass runtime checks"
    exit 0
fi

STAGE=$(mktemp -d "$HERE/$PREFIX-stage.XXXXXX")
while read -r repo file sha; do
    ARCHIVE=$HERE/$file
    if [ -L "$ARCHIVE" ]; then die "Refusing symlinked package cache: $ARCHIVE"; fi
    if [ ! -f "$ARCHIVE" ] || [ "$(sha256sum "$ARCHIVE" | awk '{print $1}')" != "$sha" ]; then
        curl --retry 3 --retry-all-errors -fsSL -o "$TMPD/package" \
            "$MIRROR/$repo/os/x86_64/${file//:/%3A}" || die "Download failed: $file"
        [ "$(sha256sum "$TMPD/package" | awk '{print $1}')" = "$sha" ] || die "Checksum mismatch: $file"
        mv -f -- "$TMPD/package" "$ARCHIVE"
    fi
    # The host's libc and loader remain authoritative. Extracting libc itself
    # would shadow the system runtime through LD_LIBRARY_PATH.
    case "$file" in glibc-*|linux-api-headers-*) SUBTREE=usr/include ;; *) SUBTREE=usr ;; esac
    tar --zstd -xf "$ARCHIVE" -C "$STAGE" "$SUBTREE"
    echo "Extracted $file from $repo"
done < <(tail -n +4 "$TMPD/manifest")
check_env "$STAGE" \
    || die "Downloaded dependencies do not run on this host; the previous cache was preserved"
cp "$TMPD/manifest" "$STAGE/.bc250-build-deps"
if [ -d "$DEPS" ]; then
    PREVIOUS=$(mktemp -d "$HERE/$PREFIX-previous.XXXXXX")
    rmdir "$PREVIOUS"
    mv -- "$DEPS" "$PREVIOUS"
fi
mv -- "$STAGE" "$DEPS"
STAGE=
echo "Build dependencies installed for $CHANNEL"
if [ -n "$PREVIOUS" ] && [ "$PROFILE" = rust ]; then
    # The verified archives remain cached here, so a superseded ~700 MiB
    # toolchain tree is not worth keeping.
    rm -rf -- "$PREVIOUS"
    PREVIOUS=
elif [ -n "$PREVIOUS" ]; then
    echo "Previous dependency cache retained at $PREVIOUS"
fi
