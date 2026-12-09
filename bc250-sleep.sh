#!/usr/bin/env bash
# Install and manage the upstream BC-250 sleep package on SteamOS.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${BASH_SOURCE[0]}" == "$0" && -f "$SCRIPT_DIR/scripts/feature-tracking.sh" \
    && ! -L "$SCRIPT_DIR/scripts/feature-tracking.sh" ]]; then
    source "$SCRIPT_DIR/scripts/feature-tracking.sh" sleep status "$@"
fi

RELEASE="v1.2.3"
COMMIT="809a57c906b0ce617cf142216d88050a3fdfb36c"
ARCHIVE_SHA256="aa25fd7d3948fc097156490ab19443c10d69620fbb15e56110c87e57fbcbdcf9"
SLEEP_DIR=/etc/bc250-sleep
SYSTEMD_DIR=/etc/systemd/system
DROPIN="$SYSTEMD_DIR/systemd-suspend.service.d/bc250-sleep.conf"
POWEROFF_DROPIN="$SYSTEMD_DIR/systemd-poweroff.service.d/bc250-sleep.conf"
BOOT_UNIT="$SYSTEMD_DIR/bc250-sleep-boot.service"
UPDATE_UNIT="$SYSTEMD_DIR/bc250-sleep-update.service"
KEEP=/etc/atomic-update.conf.d/bc250-sleep.conf
POWER_HEAL_UNIT="$SYSTEMD_DIR/bc250-acpi-heal.service"
POWER_HEAL_HELPER=/var/lib/bc250-control/helper/bc250-acpi-heal

die() { printf '[bc250-sleep] %s\n' "$*" >&2; exit 1; }
require_root() { [[ $EUID -eq 0 ]] || die "Run with sudo."; }

has_artifacts() {
    [[ -e "$DROPIN" || -e "$POWEROFF_DROPIN" || -e "$BOOT_UNIT" \
        || -e "$UPDATE_UNIT" || -e "$KEEP" ]]
}

installed() {
    [[ -x "$SLEEP_DIR/bc250-sleep" && -x "$SLEEP_DIR/bc250-update" \
        && -f "$DROPIN" && -f "$BOOT_UNIT" && -f "$UPDATE_UNIT" && -f "$KEEP" ]] \
        && systemctl is-enabled --quiet bc250-sleep-boot.service \
        && systemctl is-enabled --quiet bc250-sleep-update.service
}

status() {
    if ! has_artifacts; then
        echo "state: not-installed"
        return 1
    fi
    if ! installed; then
        echo "state: incomplete"
        return 2
    fi
    local output version=unknown
    [[ ! -r "$SLEEP_DIR/VERSION" ]] || version=$(< "$SLEEP_DIR/VERSION")
    printf 'version: %s\n' "$version"
    if ! output=$("$SLEEP_DIR/bc250-sleep" status); then
        echo "state: incomplete"
        return 2
    fi
    printf '%s\n' "$output"
    if [[ -f "$POWER_HEAL_UNIT" ]] \
        && ! grep -q 'compose_acpi_boot_archive' "$POWER_HEAL_HELPER" 2>/dev/null; then
        echo "ACPI integration: older toolkit boot repair may remove the S3 table; run sleep update"
        echo "state: attention"
        return 2
    fi
    if { grep -qx 'the Sleep button: s3' <<< "$output" \
            && grep -q '^S3 sleep: ready, the session goes through it' <<< "$output"; } \
        || { grep -qx 'the Sleep button: hibernate' <<< "$output" \
            && grep -q '^hibernation: ready' <<< "$output"; }; then
        echo "state: ready"
        return 0
    fi
    echo "state: attention"
    return 2
}

refresh_power_acpi() {
    # Older toolkit installations restore only the C/P-state tables. Refresh
    # their boot repair helper so it includes the sleep table when configured.
    if [[ -f "$POWER_HEAL_UNIT" ]]; then
        bash "$SCRIPT_DIR/bc250-power.sh" acpi
    fi
}

run_upstream_installer() (
    local operation="$1" work archive source
    require_root
    if [[ "$operation" == install ]]; then
        [[ "$(cat /sys/class/dmi/id/board_name 2>/dev/null)" == "AMD BC-250" ]] \
            || die "The upstream installer requires an AMD BC-250 board."
    elif ! has_artifacts; then
        echo "BC-250 Sleep is not installed."
        return 0
    fi
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    archive="$work/source.tar.gz"
    source="$work/bc250-sleep-$COMMIT"
    printf 'Downloading BC-250 Sleep %s...\n' "$RELEASE"
    curl -fL --retry 3 --output "$archive" \
        "https://codeload.github.com/superkeka/bc250-sleep/tar.gz/$COMMIT"
    printf '%s  %s\n' "$ARCHIVE_SHA256" "$archive" | sha256sum -c - \
        || die "BC-250 Sleep source checksum mismatch."
    tar -xzf "$archive" --no-same-owner --no-same-permissions -C "$work"
    if [[ "$operation" == install ]]; then
        bash "$source/install.sh"
        installed || die "BC-250 Sleep installation is incomplete."
    else
        bash "$source/install.sh" --uninstall
        ! has_artifacts || die "BC-250 Sleep removal is incomplete."
    fi
    refresh_power_acpi
    echo "Reboot to apply the sleep/ACPI changes."
)

usage() {
    echo "Usage: $0 [status|installed|present|install|update|uninstall|mode s3|mode hibernate|shutdown wake|shutdown default]"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    case "${1:-status}" in
        status) (($# <= 1)) || die "$(usage)"; status ;;
        installed)
            (($# == 1)) || die "$(usage)"
            if installed; then echo installed; else echo not-installed; exit 1; fi
            ;;
        present) (($# == 1)) || die "$(usage)"; has_artifacts ;;
        install|uninstall) (($# == 1)) || die "$(usage)"; run_upstream_installer "$1" ;;
        update)
            (($# == 1)) || die "$(usage)"
            require_root
            installed || die "Install BC-250 Sleep first."
            "$SLEEP_DIR/bc250-update"
            refresh_power_acpi
            ;;
        mode|shutdown)
            (($# == 2)) || die "$(usage)"
            case "$1:$2" in mode:s3|mode:hibernate|shutdown:wake|shutdown:default) ;; *) die "$(usage)" ;; esac
            require_root
            installed || die "Install BC-250 Sleep first."
            "$SLEEP_DIR/bc250-sleep" "$@"
            ;;
        help|--help|-h) usage ;;
        *) die "$(usage)" ;;
    esac
fi
