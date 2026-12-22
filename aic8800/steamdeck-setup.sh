#!/bin/bash
# One-shot (re)setup of an AIC8800 USB WiFi dongle on the Steam Deck.
# Run:  sudo bash steamdeck-setup.sh [install|uninstall]
#       bash steamdeck-setup.sh status
#
# SteamOS updates/reinstalls wipe /usr (build tools + installed modules).
# This script restores everything:
#   1. unlock the read-only rootfs
#   2. install build tools (make/gcc/...)
#   3. fetch kernel headers matching the running kernel (into the repo, no rootfs pollution)
#   4. build aic_load_fw.ko + aic8800_fdrv.ko + aic_zlp_quirk.ko
#   5. install them to /usr/lib/modules/$(uname -r)/updates/aic8800 + depmod
#   6. write /etc configs (usb_modeswitch, udev rule, modprobe firmware path)
#   7. relock the rootfs and switch the dongle to WiFi mode
#
# The setup registers its /etc files in SteamOS's atomic-update keep list.
# Run setup after a kernel update; the boot service can rebuild from published
# headers but deliberately leaves the expensive source fallback interactive.
set -euo pipefail

if [[ "${BASH_SOURCE[0]:-}" == "$0" ]]; then
    _bc250_hook="$(dirname -- "${BASH_SOURCE[0]}")/../scripts/feature-tracking.sh"
    if [[ -f "$_bc250_hook" && ! -L "$_bc250_hook" ]]; then source "$_bc250_hook" aic install "$@"; fi
    unset _bc250_hook
fi

ROOT_DATA_DIR=/var/lib/bc250-control
AIC_DATA_DIR=$ROOT_DATA_DIR/aic8800
ROOT_SOURCE=$AIC_DATA_DIR/source
ROOT_HELPER=$ROOT_DATA_DIR/helper/aic8800-ensure-modules
UNINSTALL_PENDING=$AIC_DATA_DIR/uninstall-pending
SERVICE_UNIT=/etc/systemd/system/aic8800-modules.service
MODESWITCH_ID_FILE=/etc/aic8800-modeswitch-id
KREL=$(uname -r)

log() { echo "[aic8800] $*"; }

usb_device_has_id() {
    local expected_vendor="$1" expected_product="$2" device vendor product
    for device in /sys/bus/usb/devices/*; do
        [ -r "$device/idVendor" ] && [ -r "$device/idProduct" ] || continue
        vendor=$(<"$device/idVendor")
        product=$(<"$device/idProduct")
        [ "${vendor,,}" = "$expected_vendor" ] \
            && [ "${product,,}" = "$expected_product" ] && return 0
    done
    return 1
}

runtime_artifact_present() {
    local path
    for path in \
        /usr/lib/modules/*/updates/aic8800/aic_load_fw.ko \
        /usr/lib/modules/*/updates/aic8800/aic8800_fdrv.ko \
        /usr/lib/modules/*/updates/aic8800/aic_zlp_quirk.ko \
        "$AIC_DATA_DIR/firmware" "$AIC_DATA_DIR/modules" "$ROOT_HELPER" \
        "$UNINSTALL_PENDING" \
        /etc/modprobe.d/aic8800.conf \
        /etc/udev/rules.d/40-aic8800-modeswitch.rules \
        "$MODESWITCH_ID_FILE" /etc/usb_modeswitch.d/1111:1111 "$SERVICE_UNIT"; do
        [ ! -e "$path" ] && [ ! -L "$path" ] || return 0
    done
    return 1
}

show_status() {
    local failed=0 state module_dir module_stage

    if ! runtime_artifact_present; then
        log "state: not-installed"
        if [ -d "$ROOT_SOURCE" ]; then
            log "persistent source: preserved ($ROOT_SOURCE)"
        fi
        return 1
    fi

    module_dir="/usr/lib/modules/$KREL/updates/aic8800"
    module_stage="$AIC_DATA_DIR/modules/$KREL"
    if [ -s "$module_dir/aic_load_fw.ko" ] \
       && [ -s "$module_dir/aic8800_fdrv.ko" ] \
       && [ -s "$module_dir/aic_zlp_quirk.ko" ]; then
        state=installed
    elif [ -s "$module_stage/aic_load_fw.ko" ] \
         && [ -s "$module_stage/aic8800_fdrv.ko" ] \
         && [ -s "$module_stage/aic_zlp_quirk.ko" ]; then
        state=staged
    else
        state=missing
        failed=1
    fi
    log "modules for $KREL: $state"

    if [ -d /sys/module/aic_load_fw ] && [ -d /sys/module/aic8800_fdrv ]; then
        state=loaded
    else
        state=not-loaded
    fi
    log "module runtime: $state"

    if usb_device_has_id 368b 8d81 || usb_device_has_id a69c 8d81; then
        if [ -d /sys/module/aic_zlp_quirk ]; then
            state=loaded
        else
            state=required-but-not-loaded
            failed=1
        fi
    else
        state=not-required
    fi
    log "Bluetooth ZLP quirk: $state"

    if [ -s "$SERVICE_UNIT" ] \
       && command -v systemctl >/dev/null 2>&1 \
       && systemctl is-enabled aic8800-modules.service >/dev/null 2>&1; then
        if [ ! -s "$ROOT_HELPER" ] || [ ! -x "$ROOT_HELPER" ] \
           || [ ! -s "$ROOT_SOURCE/Makefile" ]; then
            state=incomplete
            failed=1
        elif systemctl is-failed --quiet aic8800-modules.service; then
            state=failed
            failed=1
        else
            state=enabled
        fi
    else
        state=disabled
        failed=1
    fi
    log "repair service: $state"

    if [ -d "$module_stage" ]; then
        if [ -s "$module_stage/aic_load_fw.ko" ] \
           && [ -s "$module_stage/aic8800_fdrv.ko" ] \
           && [ -s "$module_stage/aic_zlp_quirk.ko" ]; then
            state=available
        else
            state=incomplete
            failed=1
        fi
        log "persistent module cache: $state"
    fi

    if [ -f "$ROOT_SOURCE/fetch-steamos-package.sh" ] \
       && [ ! -s "$ROOT_SOURCE/fetch-steamos-package.sh" ]; then
        log "kernel header fetcher: empty"
        failed=1
    fi

    if [ -f "$MODESWITCH_ID_FILE" ]; then
        modeswitch_id=$(<"$MODESWITCH_ID_FILE")
    else
        modeswitch_id=1111:1111
    fi
    if [[ "$modeswitch_id" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$ ]] \
       && [ -f /etc/modprobe.d/aic8800.conf ] \
       && grep -Fxq 'blacklist aic_load_fw' /etc/modprobe.d/aic8800.conf \
       && [ -f /etc/udev/rules.d/40-aic8800-modeswitch.rules ] \
       && [ -f "/etc/usb_modeswitch.d/$modeswitch_id" ]; then
        state=installed
    else
        state=incomplete
        failed=1
    fi
    log "device configuration: $state"

    if [ -d "$AIC_DATA_DIR/firmware" ]; then
        state=installed
    else
        state=missing
        failed=1
    fi
    log "runtime firmware: $state"
    if command -v nmcli >/dev/null 2>&1; then
        log "Wi-Fi radio: $(nmcli -t -f WIFI radio 2>/dev/null || true)"
        nmcli -t -f DEVICE,TYPE,STATE device status 2>/dev/null || true
    fi
    if command -v steamos-wifi-set-backend >/dev/null 2>&1; then
        log "configured Wi-Fi backend: $(steamos-wifi-set-backend --check 2>/dev/null || true)"
    fi
    if [ "$failed" = 0 ]; then
        log "state: installed"
    else
        log "state: incomplete"
    fi
    return "$failed"
}

UNINSTALL_ROOTFS_WAS_READONLY=0
restore_uninstall_rootfs() {
    local rc=$?
    trap - EXIT
    if [ "$UNINSTALL_ROOTFS_WAS_READONLY" = 1 ]; then
        steamos-readonly enable || rc=1
        UNINSTALL_ROOTFS_WAS_READONLY=0
    fi
    exit "$rc"
}

uninstall_aic8800() {
    local module path rel existing modeswitch_id reboot_required=0 modules_removed=0
    local update_persist
    local affected_releases=()

    [ "$(id -u)" = 0 ] || { log "uninstall requires root; run: sudo bash $0 uninstall" >&2; return 1; }

    # Stop and disable automatic repair before removing any of its inputs.
    if command -v systemctl >/dev/null 2>&1; then
        systemctl disable --now aic8800-modules.service >/dev/null 2>&1 || true
        if systemctl is-active --quiet aic8800-modules.service \
           || systemctl is-enabled --quiet aic8800-modules.service; then
            log "could not disable the repair service; refusing uninstall" >&2
            return 1
        fi
    fi
    command -v flock >/dev/null || { log "flock is required" >&2; return 1; }
    exec 9>/run/lock/bc250-aic8800.lock
    flock 9
    trap restore_uninstall_rootfs EXIT
    update_persist="$(cd "$(dirname "$0")/.." && pwd)/bc250-update-persistence.sh"
    [ -f "$update_persist" ] && [ ! -L "$update_persist" ] \
        || { log "update persistence helper is missing or unsafe: $update_persist" >&2; return 1; }

    if [ -e "$UNINSTALL_PENDING" ] || [ -L "$UNINSTALL_PENDING" ]; then
        [ -f "$UNINSTALL_PENDING" ] && [ ! -L "$UNINSTALL_PENDING" ] \
            || { log "unsafe pending rollback state: $UNINSTALL_PENDING" >&2; return 1; }
        while IFS= read -r rel; do
            [ -n "$rel" ] || continue
            [[ "$rel" =~ ^[A-Za-z0-9._+-]+$ ]] \
                || { log "unsafe pending kernel release: $rel" >&2; return 1; }
            affected_releases+=("$rel")
        done < "$UNINSTALL_PENDING"
        modules_removed=1
    fi

    for module in aic_zlp_quirk aic8800_fdrv aic_load_fw; do
        if [ -d "/sys/module/$module" ]; then
            if ! modprobe -r "$module"; then
                log "could not unload $module; removal will finish after reboot"
                reboot_required=1
            fi
        fi
    done

    if steamos-readonly status 2>/dev/null | grep -qi enabled; then
        steamos-readonly disable
        UNINSTALL_ROOTFS_WAS_READONLY=1
    fi

    for path in /usr/lib/modules/*/updates/aic8800/aic_load_fw.ko \
                /usr/lib/modules/*/updates/aic8800/aic8800_fdrv.ko \
                /usr/lib/modules/*/updates/aic8800/aic_zlp_quirk.ko; do
        [ -e "$path" ] || [ -L "$path" ] || continue
        [ -f "$path" ] && [ ! -L "$path" ] \
            || { log "refusing unsafe module path: $path" >&2; return 1; }
        rel=${path#/usr/lib/modules/}
        rel=${rel%%/*}
        if [[ ! "$rel" =~ ^[A-Za-z0-9._+-]+$ ]]; then
            log "refusing module under unsafe kernel release: $rel"
            return 1
        fi
        existing=0
        for module in "${affected_releases[@]}"; do
            [ "$module" != "$rel" ] || existing=1
        done
        if [ "$existing" = 0 ]; then
            affected_releases+=("$rel")
        fi
        modules_removed=1
    done
    if [ "${#affected_releases[@]}" -gt 0 ]; then
        command -v depmod >/dev/null \
            || { log "depmod is required to finish module removal" >&2; return 1; }
        command -v mkinitcpio >/dev/null \
            || { log "mkinitcpio is required to rebuild boot images" >&2; return 1; }
        install -d -o root -g root -m 0755 "$AIC_DATA_DIR"
        printf '%s\n' "${affected_releases[@]}" > "$UNINSTALL_PENDING"
        chmod 0644 "$UNINSTALL_PENDING"
    fi
    for path in /usr/lib/modules/*/updates/aic8800/aic_load_fw.ko \
                /usr/lib/modules/*/updates/aic8800/aic8800_fdrv.ko \
                /usr/lib/modules/*/updates/aic8800/aic_zlp_quirk.ko; do
        [ -e "$path" ] || [ -L "$path" ] || continue
        rm -f "$path"
    done
    for rel in "${affected_releases[@]}"; do
        rmdir "/usr/lib/modules/$rel/updates/aic8800" 2>/dev/null || true
        depmod "$rel"
    done

    modeswitch_id=1111:1111
    if [ -f "$MODESWITCH_ID_FILE" ]; then
        read -r modeswitch_id < "$MODESWITCH_ID_FILE"
        [[ "$modeswitch_id" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$ ]] \
            || { log "unsafe stored mode-switch ID: $modeswitch_id" >&2; return 1; }
    fi
    rm -f /etc/modprobe.d/aic8800.conf \
        /etc/udev/rules.d/40-aic8800-modeswitch.rules \
        "/etc/usb_modeswitch.d/$modeswitch_id" \
        /etc/usb_modeswitch.d/1111:1111 "$MODESWITCH_ID_FILE" \
        "$SERVICE_UNIT" "$ROOT_HELPER" \
        /etc/aic8800-ensure-modules.sh /etc/aic8800-paths.conf \
        /etc/systemd/system/multi-user.target.wants/aic8800-modules.service \
        /etc/systemd/system/aic8800-modules.service.d/10-bc250-storage.conf
    rmdir /etc/systemd/system/aic8800-modules.service.d 2>/dev/null || true
    rm -rf "$AIC_DATA_DIR/firmware" "$AIC_DATA_DIR/modules"

    if command -v udevadm >/dev/null 2>&1; then
        udevadm control --reload || true
    fi
    if command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload
    fi
    if [ "$modules_removed" = 1 ]; then
        mkinitcpio -P
    fi
    rm -f "$UNINSTALL_PENDING"
    bash "$update_persist" remove aic

    log "runtime modules, firmware, configuration, and repair service removed"
    log "persistent source preserved at $ROOT_SOURCE"
    log "repository source and build caches were not removed"
    if [ "$reboot_required" = 1 ]; then
        log "reboot required: yes (a module is still loaded)"
    else
        log "reboot required: no"
    fi
}

usage() {
    cat <<EOF
Usage: $0 [install|status|uninstall|help]

Install and uninstall run as root: sudo bash $0 install|uninstall
Status is read-only and runs as the logged-in user: bash $0 status
Uninstall preserves the persistent source snapshot and downloaded build caches.
EOF
}

case "${1:-install}" in
    status)
        [ "$#" = 1 ] || { usage >&2; exit 2; }
        show_status
        exit
        ;;
    uninstall)
        [ "$#" = 1 ] || { usage >&2; exit 2; }
        uninstall_aic8800
        exit
        ;;
    install)
        [ "$#" -le 1 ] || { usage >&2; exit 2; }
        ;;
    help|-h|--help)
        usage
        exit
        ;;
    *)
        usage >&2
        exit 2
        ;;
esac

[ "$(id -u)" = 0 ] || { echo "Please run with sudo."; exit 1; }
command -v flock >/dev/null || { echo "flock is required" >&2; exit 1; }
exec 9>/run/lock/bc250-aic8800.lock
flock 9

REAL_USER="${SUDO_USER:-deck}"
REAL_HOME="${REAL_HOME:-$(getent passwd "$REAL_USER" | cut -d: -f6)}"
[ -n "$REAL_HOME" ] || { echo "Could not resolve home for $REAL_USER"; exit 1; }
FIXES_REPO_DIR="${FIXES_REPO_DIR:-$REAL_HOME/.local/share/bc250-fixes/bc250-steamos}"
[ "$FIXES_REPO_DIR" = "${FIXES_REPO_DIR%[[:space:]]*}" ] \
    && [ "${FIXES_REPO_DIR#/}" != "$FIXES_REPO_DIR" ] \
    || { echo "FIXES_REPO_DIR must be an absolute path without whitespace."; exit 1; }
SCRIPT_REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
UPDATE_PERSIST_SH="$SCRIPT_REPO_DIR/bc250-update-persistence.sh"
STORAGE_SH="$SCRIPT_REPO_DIR/bc250-storage.sh"
HEADER_FETCHER="$SCRIPT_REPO_DIR/fetch-steamos-package.sh"
[ -f "$UPDATE_PERSIST_SH" ] \
    || { echo "Update persistence helper missing: $UPDATE_PERSIST_SH"; exit 1; }
[ -f "$HEADER_FETCHER" ] \
    || { echo "SteamOS package fetcher missing: $HEADER_FETCHER"; exit 1; }
if [ -d "$FIXES_REPO_DIR/aic8800" ]; then
    REPO="$FIXES_REPO_DIR/aic8800"
else
    REPO="$SCRIPT_REPO_DIR/aic8800"
fi
[ "$REPO" = "${REPO%[[:space:]]*}" ] \
    || { echo "The AIC8800 source path cannot contain whitespace."; exit 1; }
DRV=$REPO/src/USB/driver_fw/drivers/aic8800
FW_SOURCE=$REPO/src/USB/driver_fw/fw
TOOLKIT_ROOT=$(cd "$REPO/.." && pwd)
KERNEL_TREE=$TOOLKIT_ROOT/bc250-audio-fix/valve-kernel
FW=$ROOT_DATA_DIR/aic8800/firmware
BUILD_USER=$REAL_USER
ROOT_MODULE_STAGE=$ROOT_DATA_DIR/aic8800/modules/$KREL
MODESWITCH_ID=${AIC_MODESWITCH_ID:-1111:1111}
MODESWITCH_MESSAGE=${AIC_MODESWITCH_MESSAGE:-555342438765432100000000000010fd0000000000000000000000000000f3}
MODESWITCH_MESSAGE2=${AIC_MODESWITCH_MESSAGE2-}
MODESWITCH_ID=${MODESWITCH_ID,,}
if [ "$MODESWITCH_ID" = 1111:1111 ] \
   && [ -z "${AIC_MODESWITCH_MESSAGE+x}" ] \
   && [ -z "${AIC_MODESWITCH_MESSAGE2+x}" ]; then
    MODESWITCH_MESSAGE2=555342438765432100000000000010fd0000000000000000000000000000f2
fi
[[ "$MODESWITCH_ID" =~ ^[0-9a-f]{4}:[0-9a-f]{4}$ ]] \
    || { echo "AIC_MODESWITCH_ID must be a USB ID such as 1111:1111."; exit 1; }
[[ "$MODESWITCH_MESSAGE" =~ ^([0-9a-fA-F]{2})+$ ]] \
    || { echo "AIC_MODESWITCH_MESSAGE must contain an even number of hexadecimal digits."; exit 1; }
if [ -n "$MODESWITCH_MESSAGE2" ]; then
    [[ "$MODESWITCH_MESSAGE2" =~ ^([0-9a-fA-F]{2})+$ ]] \
        || { echo "AIC_MODESWITCH_MESSAGE2 must contain an even number of hexadecimal digits."; exit 1; }
fi
MODESWITCH_VENDOR=${MODESWITCH_ID%:*}
MODESWITCH_PRODUCT=${MODESWITCH_ID#*:}

[ -d "$DRV" ] || { echo "Driver source not found at $DRV"; exit 1; }
[ -d "$FW_SOURCE" ] || { echo "Firmware source not found at $FW_SOURCE"; exit 1; }
[ -f "$STORAGE_SH" ] || { echo "Storage helper missing: $STORAGE_SH"; exit 1; }
if [ -L "$DRV/steamos-headers" ]; then
    DRIVER_LINK=$DRV/steamos-headers
else
    DRIVER_LINK=$(find "$DRV" -path "$DRV/steamos-headers" -prune \
        -o -type l -print -quit)
fi
FIRMWARE_LINK=$(find "$FW_SOURCE" -type l -print -quit)
if [ -n "$DRIVER_LINK" ] || [ -n "$FIRMWARE_LINK" ]; then
    echo "Refusing to install AIC8800 source containing symlinks."
    exit 1
fi
bash "$STORAGE_SH" install

ROOTFS_WAS_READONLY=0
unlock_rootfs() {
    if steamos-readonly status 2>/dev/null | grep -qi enabled; then
        steamos-readonly disable
        ROOTFS_WAS_READONLY=1
    fi
}
relock_rootfs() {
    if [ "$ROOTFS_WAS_READONLY" = 1 ]; then
        steamos-readonly enable
        ROOTFS_WAS_READONLY=0
    fi
}
trap relock_rootfs EXIT

atomic_install() {
    local source="$1" target="$2" mode="$3" tmp
    [ -s "$source" ] || { log "Missing or empty install source: $source"; return 1; }
    tmp=$(mktemp "${target%/*}/.aic8800.XXXXXX")
    if ! install -o root -g root -m "$mode" "$source" "$tmp" \
       || [ ! -s "$tmp" ] \
       || ! sync "$tmp" || ! mv -fT "$tmp" "$target"; then
        rm -f "$tmp"
        return 1
    fi
}

repair_kernel_cache_ownership() {
    local path probe owner needs_repair
    local build_uid build_group
    build_uid=$(id -u "$BUILD_USER")
    build_group=$(id -gn "$BUILD_USER")

    for path in "$KERNEL_TREE" "$KERNEL_TREE-dot-git"; do
        [ -e "$path" ] || continue
        [ ! -L "$path" ] || { echo "Refusing symlinked kernel cache: $path"; exit 1; }

        needs_repair=0
        for probe in "$path" "$path/.git"; do
            [ -e "$probe" ] || continue
            owner=$(stat -c '%u' "$probe") \
                || { echo "Could not determine ownership of $probe"; exit 1; }
            [ "$owner" = "$build_uid" ] || needs_repair=1
        done
        if [ "$needs_repair" = 1 ]; then
            echo "Repairing kernel cache ownership for $BUILD_USER: $path"
            chown -R "$BUILD_USER:$build_group" "$path"
        fi
    done
}

find_storage_device() {
    local device vendor product

    for device in /sys/bus/usb/devices/*; do
        [ -r "$device/idVendor" ] && [ -r "$device/idProduct" ] || continue
        vendor=$(<"$device/idVendor")
        product=$(<"$device/idProduct")
        if [ "${vendor,,}:${product,,}" = "$MODESWITCH_ID" ]; then
            printf '%s\n' "${device##*/}"
            return 0
        fi
    done
    return 1
}

find_aic_msc_block_device() {
    local block parent vendor product

    for block in /sys/class/block/sd*; do
        [ -e "$block" ] || continue
        parent=$(readlink -f "$block/device")
        while [[ "$parent" = /sys/* ]]; do
            if [ -r "$parent/idVendor" ] && [ -r "$parent/idProduct" ]; then
                vendor=$(<"$parent/idVendor")
                product=$(<"$parent/idProduct")
                if [ "${vendor,,}" = a69c ]; then
                    case "${product,,}" in
                        5721|5722|5723|5724|5725|5726|5727|572a|572c|572f)
                            printf '/dev/%s\n' "${block##*/}"
                            return 0
                            ;;
                    esac
                fi
            fi
            [ "$parent" != /sys ] || break
            parent=${parent%/*}
        done
    done
    return 1
}

find_wifi_device_id() {
    local expected_device="${1:-}" device vendor product vendor_upper product_upper alias

    for device in /sys/bus/usb/devices/*; do
        [ -r "$device/idVendor" ] && [ -r "$device/idProduct" ] || continue
        if [ -n "$expected_device" ] && [ "${device##*/}" != "$expected_device" ]; then
            continue
        fi

        vendor=$(<"$device/idVendor")
        product=$(<"$device/idProduct")
        vendor_upper=$(printf '%s' "$vendor" | tr '[:lower:]' '[:upper:]')
        product_upper=$(printf '%s' "$product" | tr '[:lower:]' '[:upper:]')
        while IFS= read -r alias; do
            case "$alias" in
                "usb:v${vendor_upper}p${product_upper}"*)
                    printf '%s:%s\n' "$vendor" "$product"
                    return 0
                    ;;
            esac
        done < <(modinfo -F alias aic8800_fdrv 2>/dev/null)
    done
    return 1
}

echo "== [1/7] Unlocking rootfs =="
unlock_rootfs

echo "== [2/7] Installing build tools =="
pacman-key --init >/dev/null 2>&1 || true
pacman-key --populate archlinux holo >/dev/null 2>&1 || true
# Keep package installation aligned with the repository database shipped in the
# active SteamOS image; -Sy can turn beta images into unsupported partial upgrades.
pacman -S --noconfirm --needed base-devel git util-linux usb_modeswitch
relock_rootfs

echo "== [3/7] Kernel headers for $KREL =="
repair_kernel_cache_ownership
if [ ! -d "$DRV/steamos-headers/usr/lib/modules/$KREL/build" ]; then
    runuser -u "$BUILD_USER" -- make -C "$DRV" steamos-headers
else
    echo "already present, skipping download"
fi

echo "== [4/7] Building driver =="
runuser -u "$BUILD_USER" -- make -C "$DRV" clean
# Plain nproc obeys the video-codec feature's system-wide OMP_NUM_THREADS=2.
runuser -u "$BUILD_USER" -- make -C "$DRV" -j"$(env -u OMP_NUM_THREADS -u OMP_THREAD_LIMIT nproc)"
for module in "$DRV/aic_load_fw/aic_load_fw.ko" \
              "$DRV/aic8800_fdrv/aic8800_fdrv.ko" \
              "$DRV/aic_zlp_quirk/aic_zlp_quirk.ko"; do
    BUILT_REL=$(modinfo -F vermagic "$module" 2>/dev/null | cut -d' ' -f1)
    [ "$BUILT_REL" = "$KREL" ] \
        || { echo "Built module $module targets '$BUILT_REL', expected '$KREL'."; exit 1; }
done

echo "== [5/7] Installing modules =="
unlock_rootfs
make -C "$DRV" install

echo "== [6/7] Writing /etc configuration =="
mkdir -p /etc/usb_modeswitch.d /etc/udev/rules.d /etc/modprobe.d

# Some dongles enumerate as fake USB mass storage. Their manufacturer-specific
# VID/PID and SCSI switch message can be overridden at install time.
if [ -f "$MODESWITCH_ID_FILE" ]; then
    read -r previous_modeswitch_id < "$MODESWITCH_ID_FILE"
    if [[ "$previous_modeswitch_id" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$ ]] \
       && [ "${previous_modeswitch_id,,}" != "$MODESWITCH_ID" ]; then
        rm -f "/etc/usb_modeswitch.d/$previous_modeswitch_id"
    fi
fi
{
    printf '%s\n' \
        '# AIC8800 WiFi dongle: fake mass-storage -> WiFi mode' \
        "DefaultVendor=0x$MODESWITCH_VENDOR" \
        "DefaultProduct=0x$MODESWITCH_PRODUCT" \
        "MessageContent=\"$MODESWITCH_MESSAGE\""
    if [ -n "$MODESWITCH_MESSAGE2" ]; then
        printf 'MessageContent2="%s"\nNeedResponse=1\n' "$MODESWITCH_MESSAGE2"
    else
        printf '%s\n' 'ResetUSB=1'
    fi
    if [ "$MODESWITCH_ID" = 1111:1111 ]; then
        printf '%s\n' 'TargetVendor=0xa69c' 'TargetProduct=0x8d80'
    fi
} > "/etc/usb_modeswitch.d/$MODESWITCH_ID"

cat > /etc/udev/rules.d/40-aic8800-modeswitch.rules <<EOF
# AIC8800 WiFi dongle: auto-switch from fake mass-storage to WiFi mode
ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="$MODESWITCH_VENDOR", ATTR{idProduct}=="$MODESWITCH_PRODUCT", RUN+="/usr/lib/udev/usb_modeswitch '%b/%k'"
# A negative delay keeps autosuspend disabled even if btusb later enables auto mode.
ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="a69c", ATTR{idProduct}=="8d81", TEST=="power/autosuspend_delay_ms", ATTR{power/autosuspend_delay_ms}="-1", ATTR{power/control}="on"
ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="368b", ATTR{idProduct}=="8d81", TEST=="power/autosuspend_delay_ms", ATTR{power/autosuspend_delay_ms}="-1", ATTR{power/control}="on"
# AIC OEM adapters switch their SCSI mass-storage personality by ejecting it.
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="5721", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="5722", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="5723", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="5724", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="5725", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="5726", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="5727", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="572a", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="572c", RUN+="/usr/bin/eject /dev/%k"
KERNEL=="sd*", ATTRS{idVendor}=="a69c", ATTRS{idProduct}=="572f", RUN+="/usr/bin/eject /dev/%k"
EOF
printf '%s\n' "$MODESWITCH_ID" > "$MODESWITCH_ID_FILE"

cat > /etc/modprobe.d/aic8800.conf <<EOF
# udev can discover a firmware-loader device before persistent storage is mounted. The
# boot service loads this module explicitly after storage recovery.
blacklist aic_load_fw
options aic_load_fw aic_fw_path=$FW
EOF

rm -rf "$FW" "$ROOT_SOURCE"
install -d -o root -g root -m 0755 "$FW" "$ROOT_SOURCE" \
    "$(dirname "$ROOT_HELPER")"
cp -RL "$FW_SOURCE"/. "$FW"/
cp -a "$DRV"/. "$ROOT_SOURCE"/
# Headers and source trees are downloaded build input, not trusted source. The
# boot helper fetches exact packaged headers but never prepares kernel source.
rm -rf "$ROOT_SOURCE/steamos-headers"
atomic_install "$HEADER_FETCHER" "$ROOT_SOURCE/fetch-steamos-package.sh" 0755
install -d -o root -g root -m 0755 "$ROOT_MODULE_STAGE"
atomic_install "$DRV/aic_load_fw/aic_load_fw.ko" "$ROOT_MODULE_STAGE/aic_load_fw.ko" 0644
atomic_install "$DRV/aic8800_fdrv/aic8800_fdrv.ko" "$ROOT_MODULE_STAGE/aic8800_fdrv.ko" 0644
atomic_install "$DRV/aic_zlp_quirk/aic_zlp_quirk.ko" "$ROOT_MODULE_STAGE/aic_zlp_quirk.ko" 0644
chown -R root:root "$ROOT_DATA_DIR/aic8800"
chmod -R go-w "$ROOT_DATA_DIR/aic8800"
bash -n "$REPO/aic8800-ensure-modules.sh"
atomic_install "$REPO/aic8800-ensure-modules.sh" "$ROOT_HELPER" 0755
sync -f "$ROOT_DATA_DIR"
install -m 644 "$REPO/aic8800-modules.service" /etc/systemd/system/aic8800-modules.service
sed -i "/^RequiresMountsFor=/c RequiresMountsFor=$ROOT_DATA_DIR" /etc/systemd/system/aic8800-modules.service
rm -f /etc/aic8800-ensure-modules.sh
rm -f /etc/aic8800-paths.conf

udevadm control --reload
systemctl daemon-reload
systemctl enable aic8800-modules.service >/dev/null
bash "$UPDATE_PERSIST_SH" install aic

# A driver reload can fail hard. Commit all recovery artifacts and module
# installation to disk before attempting it.
sync -f "$ROOT_DATA_DIR" /etc "/usr/lib/modules/$KREL"

echo "== [7/7] Relocking rootfs =="
relock_rootfs

# Source-only preparation can omit Module.symvers, so make the runtime WiFi
# dependency explicit instead of relying solely on generated module metadata.
# Always unload the old modules first, including a failed firmware-loader
# binding that has no runtime WiFi USB identity yet.
for module in aic_zlp_quirk aic8800_fdrv aic_load_fw; do
    if [ -d "/sys/module/$module" ]; then
        modprobe -r "$module"
    fi
done
modprobe cfg80211
modprobe aic_load_fw
modprobe aic8800_fdrv

if msc_block=$(find_aic_msc_block_device); then
    echo "Ejecting AIC mass-storage mode device $msc_block..."
    eject "$msc_block" || true
    wifi_id=
    for _ in {1..15}; do
        if wifi_id=$(find_wifi_device_id); then
            break
        fi
        sleep 1
    done
    if [ -n "$wifi_id" ]; then
        echo "Dongle switched to WiFi mode as $wifi_id."
        if [ "$wifi_id" = 368b:8d81 ] || [ "$wifi_id" = a69c:8d81 ]; then
            modprobe aic_zlp_quirk
        fi
    else
        echo "WiFi device did not appear; check: journalctl -k -u systemd-udevd"
    fi
elif storage_device=$(find_storage_device); then
    echo "Switching dongle to WiFi mode..."
    modeswitch_args=(-v "$MODESWITCH_VENDOR" -p "$MODESWITCH_PRODUCT" -M "$MODESWITCH_MESSAGE")
    if [ -n "$MODESWITCH_MESSAGE2" ]; then
        modeswitch_args+=(-2 "$MODESWITCH_MESSAGE2")
    else
        modeswitch_args+=(-R)
    fi
    usb_modeswitch "${modeswitch_args[@]}" || true

    wifi_id=
    for _ in {1..15}; do
        if wifi_id=$(find_wifi_device_id "$storage_device"); then
            break
        fi
        sleep 1
    done
    if [ -n "$wifi_id" ]; then
        echo "Dongle switched to WiFi mode as $wifi_id."
        if [ "$wifi_id" = 368b:8d81 ] || [ "$wifi_id" = a69c:8d81 ]; then
            modprobe aic_zlp_quirk
        fi
    else
        echo "WiFi device did not appear; check: journalctl -k -u systemd-udevd"
    fi
elif wifi_id=$(find_wifi_device_id); then
    echo "Dongle in WiFi mode as $wifi_id."
    if [ "$wifi_id" = 368b:8d81 ] || [ "$wifi_id" = a69c:8d81 ]; then
        modprobe aic_zlp_quirk
    fi
else
    echo "Dongle not detected - plug it in and it will switch automatically."
fi

# Apply the device-specific power policy to an adapter already plugged in.
for device in /sys/bus/usb/devices/*; do
    [ -r "$device/idVendor" ] && [ -r "$device/idProduct" ] || continue
    vendor=$(<"$device/idVendor")
    product=$(<"$device/idProduct")
    case "${vendor,,}:${product,,}" in
        368b:8d81|a69c:8d81)
            [ ! -w "$device/power/autosuspend_delay_ms" ] || printf '%s\n' -1 > "$device/power/autosuspend_delay_ms"
            [ ! -w "$device/power/control" ] || printf 'on\n' > "$device/power/control"
            ;;
    esac
done

# Use the same recovery path as boot, including loader-only devices.
# The service acquires our install lock itself.
flock -u 9
systemctl restart aic8800-modules.service

echo "Done."
