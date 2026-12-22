#!/bin/bash
# Fetch an exact SteamOS package from whichever stable Jupiter channel carries it.
# Exit 3 means every successfully contacted channel definitively lacked it;
# other retrieval failures exit 1 so callers do not mistake an outage for 404.
#
# Valve can publish different builds under one filename (jupiter-main,
# jupiter-3.9 and jupiter-3.10 each carried their own
# linux-neptune-72-headers-7.2.15.valve.stable3.9.3-1). For a kernel headers
# package whose kernel is installed locally, only the build whose BUILDDATE
# matches the installed kernel is accepted, cached copies included. The host's
# own pacman channel is probed first. STEAMOS_EXPECT_BUILDDATE=<epoch> sets the
# expected build explicitly (e.g. when fetching from another machine).
set -euo pipefail

[ "$#" = 2 ] || { echo "Usage: $0 <package.pkg.tar.zst> <destination>" >&2; exit 2; }

PACKAGE=$1
DEST=$2
MIRROR=${MIRROR:-https://steamdeck-packages.steamos.cloud/archlinux-mirror}

case "$PACKAGE" in
    */*|'') echo "Invalid package filename: $PACKAGE" >&2; exit 2 ;;
    *.pkg.tar.zst) ;;
    *) echo "Unsupported package filename: $PACKAGE" >&2; exit 2 ;;
esac

valid_archive() {
    [ -s "$1" ] && tar --zstd -tf "$1" >/dev/null 2>&1
}

package_builddate() {
    tar --zstd -xOf "$1" .PKGINFO 2>/dev/null \
        | awk -F' = ' '$1 == "builddate" { print $2; exit }'
}

# BUILDDATE of the locally installed kernel this headers package belongs to.
installed_kernel_builddate() {
    local base version dbpath desc
    [[ "$PACKAGE" =~ ^(linux-[A-Za-z0-9._+]+(-[A-Za-z0-9._+]+)*)-headers-([^-/]+-[^-/]+)-x86_64\.pkg\.tar\.zst$ ]] \
        || return 0
    base=${BASH_REMATCH[1]}
    version=${BASH_REMATCH[3]}
    dbpath=${PACMAN_DBPATH:-}
    if [ -z "$dbpath" ]; then
        dbpath=$(pacman-conf DBPath 2>/dev/null) || dbpath=
        dbpath=${dbpath:-/var/lib/pacman}
    fi
    desc=${dbpath%/}/local/$base-$version/desc
    [ -f "$desc" ] || return 0
    awk '/^%BUILDDATE%$/ { getline; print; exit }' "$desc"
}

EXPECTED=${STEAMOS_EXPECT_BUILDDATE:-$(installed_kernel_builddate)}
[ -z "$EXPECTED" ] || [[ "$EXPECTED" =~ ^[0-9]+$ ]] \
    || { echo "Invalid expected build date: $EXPECTED" >&2; exit 2; }

matches_expected() {
    [ -z "$EXPECTED" ] || [ "$(package_builddate "$1")" = "$EXPECTED" ]
}

if valid_archive "$DEST"; then
    if matches_expected "$DEST"; then
        echo "Already downloaded: $PACKAGE"
        exit 0
    fi
    echo "Cached $PACKAGE is a different build than the installed kernel" \
        "(builddate $(package_builddate "$DEST") != $EXPECTED); refetching." >&2
    rm -f "$DEST"
fi

mkdir -p "$(dirname "$DEST")"
TMP=$(mktemp "${DEST}.part.XXXXXX")
trap 'rm -f "$TMP"' EXIT

if [ -n "${HDR_REPOS:-}" ]; then
    REPOS=$HDR_REPOS
else
    # The channel this host installs from carries the build that is actually
    # running; probe it first. Versioned release channels often carry packages
    # that are absent from jupiter-main. Ignore staging/CI channels, which are
    # not shipped releases.
    HOST_REPOS=${STEAMOS_HOST_REPOS-$(pacman-conf --repo-list 2>/dev/null \
        | grep -E '^jupiter-' | grep -vxE 'jupiter-(ci-test|staging.*)' || true)}
    INDEX=$(curl --retry 2 --connect-timeout 10 -fsSL "$MIRROR/") \
        || { echo "Could not read the SteamOS package index: $MIRROR/" >&2; exit 1; }
    DISCOVERED=$(printf '%s' "$INDEX" \
        | grep -oE 'href="jupiter-[^"/]+/"' \
        | sed 's|^href="||; s|/"$||' \
        | grep -vxE 'jupiter-(main|ci-test|staging.*)' \
        | sort -rV | tr '\n' ' ') || DISCOVERED=
    REPOS="$(printf '%s' "$HOST_REPOS" | tr '\n' ' ') jupiter-main $DISCOVERED"
fi

PROBED=
UNCERTAIN=
MISMATCHED=
for repo in $REPOS; do
    case "$repo" in
        jupiter-[A-Za-z0-9._-]*) ;;
        *) echo "Ignoring invalid SteamOS repository name: $repo" >&2; UNCERTAIN="$UNCERTAIN invalid-repository"; continue ;;
    esac
    case " $PROBED " in *" $repo "*) continue ;; esac
    PROBED="$PROBED $repo"
    URL="$MIRROR/$repo/os/x86_64/$PACKAGE"
    if ! HTTP=$(curl --retry 2 --connect-timeout 10 --max-time 20 \
        -sSIL -o /dev/null -w '%{http_code}' "$URL"); then
        UNCERTAIN="$UNCERTAIN $repo(network)"
        continue
    fi
    case "$HTTP" in
        2*) ;;
        404|410) continue ;;
        *) UNCERTAIN="$UNCERTAIN $repo(HTTP-$HTTP)"; continue ;;
    esac

    echo "Fetching $PACKAGE from $repo ..."
    if curl --retry 3 --retry-all-errors -fL -o "$TMP" "$URL" \
        && valid_archive "$TMP"; then
        if ! matches_expected "$TMP"; then
            echo "$repo carries a different build of $PACKAGE" \
                "(builddate $(package_builddate "$TMP") != installed kernel $EXPECTED); trying another channel." >&2
            MISMATCHED="$MISMATCHED $repo"
            : > "$TMP"
            continue
        fi
        mv -f "$TMP" "$DEST"
        trap - EXIT
        echo "Downloaded: $DEST"
        exit 0
    fi
    echo "Package download from $repo was incomplete or invalid; trying another channel." >&2
    UNCERTAIN="$UNCERTAIN $repo(download)"
    : > "$TMP"
done

if [ -n "$UNCERTAIN" ]; then
    echo "Could not reliably retrieve $PACKAGE from a stable Jupiter channel." >&2
    echo "Uncertain:$UNCERTAIN" >&2
    [ -z "$MISMATCHED" ] || echo "Different builds:$MISMATCHED" >&2
    STATUS=1
elif [ -n "$MISMATCHED" ]; then
    echo "Could not find the build of $PACKAGE matching the installed kernel (builddate $EXPECTED)." >&2
    echo "Different builds:$MISMATCHED" >&2
    STATUS=3
else
    echo "Could not find $PACKAGE on a stable Jupiter channel." >&2
    STATUS=3
fi
echo "Probed:${PROBED:- none}" >&2
echo "Set HDR_REPOS='jupiter-...' or MIRROR=... to override discovery." >&2
exit "$STATUS"
