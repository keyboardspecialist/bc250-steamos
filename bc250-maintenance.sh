#!/usr/bin/env bash
# Track, repair, inventory and safely remove BC-250 SteamOS toolkit components.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELF="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
POWER_SH="${POWER_SH:-$SCRIPT_DIR/bc250-power.sh}"
RAM_SH="${RAM_SH:-$SCRIPT_DIR/bc250-ram-split.sh}"
SWAP_SH="${SWAP_SH:-$SCRIPT_DIR/bc250-swap.sh}"
SLEEP_SH="${SLEEP_SH:-$SCRIPT_DIR/bc250-sleep.sh}"
COMPUTE_SH="${COMPUTE_SH:-$SCRIPT_DIR/bc250-40cu.sh}"
CEC_SH="${CEC_SH:-$SCRIPT_DIR/bc250-cec.sh}"
STORAGE_SH="${STORAGE_SH:-$SCRIPT_DIR/bc250-storage.sh}"
PERSISTENCE_SH="${PERSISTENCE_SH:-$SCRIPT_DIR/bc250-update-persistence.sh}"
AIC_SH="${AIC_SH:-$SCRIPT_DIR/aic8800/steamdeck-setup.sh}"
FAN_SH="${FAN_SH:-$SCRIPT_DIR/nct6687d/steamdeck-setup.sh}"
AUDIO_SH="${AUDIO_SH:-$SCRIPT_DIR/bc250-audio-fix/patch-driver.sh}"
AUDIO_CLEAN_SH="${AUDIO_CLEAN_SH:-$SCRIPT_DIR/bc250-audio-fix/clean.sh}"
HDMI_AC3_SH="${HDMI_AC3_SH:-$SCRIPT_DIR/hdmi-ac3/hdmi-ac3.sh}"
MESH_SH="${MESH_SH:-$SCRIPT_DIR/bc250-mesh-shader.sh}"
HELIXSR_SH="${HELIXSR_SH:-$SCRIPT_DIR/bc250-helixsr.sh}"
VIDEO_CODEC_SH="${VIDEO_CODEC_SH:-$SCRIPT_DIR/video-codec/bc250-video-codec.sh}"
PROTON_SH="${PROTON_SH:-$SCRIPT_DIR/bc250-proton.sh}"
DECKY_SH="${DECKY_SH:-$SCRIPT_DIR/decky-plugin/install.sh}"
DESKTOP_SH="${DESKTOP_SH:-$SCRIPT_DIR/desktop-control/install.sh}"
TRAINER_SH="${TRAINER_SH:-$SCRIPT_DIR/trainer/install.sh}"
TRAINER_FLATPAK_SH="${TRAINER_FLATPAK_SH:-$SCRIPT_DIR/trainer/install-flatpak.sh}"
COOLERCONTROL_SH="${COOLERCONTROL_SH:-$SCRIPT_DIR/coolercontrol/install.sh}"
SERVICE_CLIENT_DIR="${BC250_SERVICE_CLIENT_DIR:-/var/lib/bc250-control/service-clients}"
FEATURE_RECOVERY="$SCRIPT_DIR/scripts/feature-recovery.py"

COMPONENTS=(trainer desktop decky coolercontrol cec ac3 sleep power ram swap compute proton helixsr native-mesh video-codec mesh audio fan aic)
UNINSTALL_ORDER=(trainer desktop decky coolercontrol cec ac3 sleep power ram swap compute proton helixsr native-mesh video-codec mesh audio fan aic)
MESH_STATE_DIR="${BC250_MESH_STATE_DIR:-$HOME/.local/share/bc250-mesh-shader}"
HELIXSR_STATE_DIR="${BC250_HELIXSR_STATE_DIR:-$MESH_STATE_DIR/helixsr}"
MESH_GENERATOR="${BC250_GFX1013_GENERATOR:-/usr/lib/systemd/user-environment-generators/60-bc250-gfx1013}"
PROTON_STATE_DIR="${BC250_PROTON_STATE_DIR:-$HOME/.local/share/bc250-proton}"
PROTON_COMPAT_DIR="${BC250_PROTON_COMPAT_DIR:-$HOME/.local/share/Steam/compatibilitytools.d}"
R2_COMPAT_DIR="${BC250_R2_COMPAT_DIR:-$HOME/.local/share/Steam/compatibilitytools.d}"

C0=$'\033[0m'; CB=$'\033[1m'; CD=$'\033[2m'; CI=$'\033[7m'
CG=$'\033[32m'; CY=$'\033[33m'; CR=$'\033[31m'; CC=$'\033[36m'
TUI_CURSOR_HIDDEN=0

log() { echo "[bc250-maintenance] $*"; }
die() { echo "[bc250-maintenance] $*" >&2; exit 1; }
require_normal_user() {
    [[ $EUID -ne 0 ]] \
        || die "Run as the logged-in Deck user, not with sudo. This tool requests administrator access when needed."
}
require_script() { [[ -f "$1" && ! -L "$1" ]] || die "Required component script is missing or unsafe: $1"; }

feature_recovery() {
    require_script "$FEATURE_RECOVERY"
    python3 -I "$FEATURE_RECOVERY" "$@"
}

forget_feature() {
    # Do not create tracking data for users who have never used it.
    local state_home="${XDG_STATE_HOME:-$HOME/.local/state}"
    [[ -e "$state_home/bc250-toolkit/features.json" || -L "$state_home/bc250-toolkit/features.json" ]] || return 0
    feature_recovery forget "$1" --yes
}

component_label() {
    case "$1" in
        trainer) echo "BC250 Trainer" ;;
        desktop) echo "Plasma desktop control" ;;
        decky) echo "Decky plugin" ;;
        coolercontrol) echo "CoolerControl" ;;
        cec) echo "CEC integration" ;;
        ac3) echo "HDMI AC-3 surround encoding" ;;
        sleep) echo "BC-250 Sleep" ;;
        power) echo "Power management / CPU core unlock" ;;
        ram) echo "RAM / VRAM split" ;;
        swap) echo "Compressed swap" ;;
        compute) echo "GPU compute-unit unlock" ;;
        mesh) echo "Mesa / RADV async compute" ;;
        helixsr) echo "HelixSR game upscaler" ;;
        video-codec) echo "VA-API video codec" ;;
        native-mesh) echo "BC250 RADV R2" ;;
        proton) echo "BC-250 GE-Proton" ;;
        audio) echo "AMDGPU kernel fixes" ;;
        aic) echo "AIC8800 WiFi / Bluetooth" ;;
        fan) echo "NCT6687 fan-control driver" ;;
        storage) echo "Persistent infrastructure" ;;
        *) die "Unknown component: $1" ;;
    esac
}

component_script() {
    case "$1" in
        trainer) echo "$TRAINER_SH" ;;
        desktop) echo "$DESKTOP_SH" ;;
        decky) echo "$DECKY_SH" ;;
        coolercontrol) echo "$COOLERCONTROL_SH" ;;
        cec) echo "$CEC_SH" ;;
        ac3) echo "$HDMI_AC3_SH" ;;
        sleep) echo "$SLEEP_SH" ;;
        power) echo "$POWER_SH" ;;
        ram) echo "$RAM_SH" ;;
        swap) echo "$SWAP_SH" ;;
        compute) echo "$COMPUTE_SH" ;;
        mesh|native-mesh) echo "$MESH_SH" ;;
        helixsr) echo "$HELIXSR_SH" ;;
        video-codec) echo "$VIDEO_CODEC_SH" ;;
        proton) echo "$PROTON_SH" ;;
        audio) echo "$AUDIO_SH" ;;
        aic) echo "$AIC_SH" ;;
        fan) echo "$FAN_SH" ;;
        storage) echo "$STORAGE_SH" ;;
        *) die "Unknown component: $1" ;;
    esac
}

component_probe() {
    local component="$1" script
    script=$(component_script "$component")
    if [[ "$component" == helixsr && ( ! -f "$script" || -L "$script" ) ]]; then
        return 1
    fi
    require_script "$script"
    case "$component" in
        power|ram|swap|compute|cec|sleep) bash "$script" installed >/dev/null 2>&1 ;;
        trainer)
            if bash "$script" status >/dev/null 2>&1; then
                return 0
            fi
            require_script "$TRAINER_FLATPAK_SH"
            bash "$TRAINER_FLATPAK_SH" status >/dev/null 2>&1
            ;;
        native-mesh) bash "$script" status-json 2>/dev/null | grep -qF '"nativeMeshState":"ready"' ;;
        mesh) bash "$script" status-json 2>/dev/null | grep -qF '"runtimeState":"ready"' ;;
        helixsr) bash "$script" probe >/dev/null 2>&1 ;;
        desktop|decky|coolercontrol|proton|video-codec|audio|aic|fan|ac3) bash "$script" status >/dev/null 2>&1 ;;
        storage) bash "$script" installed >/dev/null 2>&1 ;;
    esac
}

component_has_artifacts() {
    case "$1" in
        trainer)
            [[ -e "$HOME/.local/libexec/bc250-trainer" \
                || -e "$HOME/.local/share/applications/io.github.keyboardspecialist.bc250trainer.desktop" \
                || -e "$HOME/.local/share/icons/hicolor/scalable/apps/io.github.keyboardspecialist.bc250trainer.svg" \
                || -e "$SERVICE_CLIENT_DIR/trainer.$(id -u)" \
                || -e "$SERVICE_CLIENT_DIR/trainer-flatpak.$(id -u)" ]] \
                || [[ -e "$HOME/.local/libexec/bc250-cracktro" \
                    || -e "$HOME/.local/share/applications/io.github.keyboardspecialist.bc250cracktro.desktop" \
                    || -e "$HOME/.local/share/icons/hicolor/scalable/apps/io.github.keyboardspecialist.bc250cracktro.svg" \
                    || -e "$SERVICE_CLIENT_DIR/cracktro.$(id -u)" ]] \
                || { command -v flatpak >/dev/null 2>&1 \
                    && flatpak info --user io.github.keyboardspecialist.bc250trainer >/dev/null 2>&1; }
            ;;
        desktop)
            [[ -e "$SERVICE_CLIENT_DIR/plasma.$(id -u)" \
                || -e "$SERVICE_CLIENT_DIR/legacy.0" \
                || -e "$HOME/.local/share/plasma/plasmoids/io.github.keyboardspecialist.bc250control" \
                || ( ! -e /var/lib/bc250-control/service-clients \
                    && ( -e /var/lib/bc250-control/desktop \
                        || -e /etc/systemd/system/bc250-control.service \
                        || -e /etc/systemd/system/bc250-desktop-control-repair.service \
                        || -e /etc/dbus-1/system.d/io.github.keyboardspecialist.BC250Control1.conf \
                        || -e /usr/share/polkit-1/actions/io.github.keyboardspecialist.bc250-control.policy \
                        || -e /etc/atomic-update.conf.d/bc250-desktop.conf \
                        || -L /etc/systemd/system/multi-user.target.wants/bc250-control.service \
                        || -L /etc/systemd/system/multi-user.target.wants/bc250-desktop-control-repair.service ) ) ]]
            ;;
        decky) [[ -e "$HOME/homebrew/plugins/BC-250 Control" ]] ;;
        coolercontrol)
            [[ -e "$HOME/.local/share/applications/org.coolercontrol.CoolerControl.bc250.desktop" \
                || -e /var/lib/bc250-control/coolercontrol/runtime \
                || -e /etc/systemd/system/bc250-coolercontrold.service \
                || -e /etc/atomic-update.conf.d/bc250-coolercontrol.conf \
                || -L /etc/systemd/system/multi-user.target.wants/bc250-coolercontrold.service ]]
            ;;
        cec)
            [[ -e "$HOME/.config/systemd/user/bc250-cec-boot-wake.service" \
                || -e /etc/systemd/system/bc250-cec-poweroff-standby.service \
                || -e /etc/systemd/system-sleep/bc250-cec-amp.sh ]]
            ;;
        ac3)
            [[ -e "$HOME/.config/wireplumber/wireplumber.conf.d/90-bc250-hdmi-ac3.conf" \
                || -e /etc/udev/rules.d/91-bc250-hdmi-ac3.rules \
                || -e /etc/atomic-update.conf.d/bc250-ac3.conf ]]
            ;;
        sleep) bash "$SLEEP_SH" present >/dev/null 2>&1 ;;
        power)
            [[ -e /etc/systemd/system/cyan-skillfish-governor-smu.service \
                || -e /etc/systemd/system/bc250-acpi-heal.service \
                || -e /etc/systemd/system/bc250-smu-oc.service ]]
            ;;
        ram)
            [[ -e /var/lib/bc250-control/bin/bc250memcfg \
                || -L /var/lib/bc250-control/bin/bc250memcfg \
                || -e /var/lib/bc250-control/ram-split/install.conf \
                || -L /var/lib/bc250-control/ram-split/install.conf \
                || -e /etc/default/grub.d/bc250-ttm.cfg \
                || -L /etc/default/grub.d/bc250-ttm.cfg \
                || -e /etc/atomic-update.conf.d/bc250-ram.conf \
                || -L /etc/atomic-update.conf.d/bc250-ram.conf ]]
            ;;
        swap)
            [[ -e /var/lib/bc250-control/swap/install.conf \
                || -e /var/lib/bc250-control/swap/swapfile \
                || -e /etc/systemd/zram-generator.conf.d/90-bc250-swap.conf \
                || -e /etc/tmpfiles.d/00-bc250-zswap.conf \
                || -e /etc/systemd/system/bc250-zswap-setup.service \
                || -e '/etc/systemd/system/var-lib-bc250\x2dcontrol-swap-swapfile.swap' \
                || -L '/etc/systemd/system/swap.target.wants/var-lib-bc250\x2dcontrol-swap-swapfile.swap' \
                || -e /etc/atomic-update.conf.d/bc250-swap.conf ]]
            ;;
        compute) [[ -e /etc/systemd/system/bc250-cu-live-manager.service ]] ;;
        mesh)
            [[ -e "$MESH_STATE_DIR/install.conf" \
                || -e "$MESH_STATE_DIR/install-transaction" \
                || -e "$HOME/radeon_driconf_icd.x86_64.json" \
                || -e "$MESH_GENERATOR" || -L "$MESH_GENERATOR" \
                || -e /usr/lib/libvulkan_radeon_driconf.so ]] \
                || grep -qF '<!-- BEGIN BC250 MESH SHADER MANAGED -->' "$HOME/.drirc" 2>/dev/null
            ;;
        helixsr)
            local installs="$HELIXSR_STATE_DIR/installs" record
            [[ -L "$HELIXSR_STATE_DIR" || ( -e "$HELIXSR_STATE_DIR" && ! -d "$HELIXSR_STATE_DIR" ) \
                || -L "$installs" || ( -e "$installs" && ! -d "$installs" ) ]] && return 0
            for record in "$installs"/* "$installs"/.[!.]* "$installs"/..?*; do
                [[ -e "$record" || -L "$record" ]] && return 0
            done
            return 1
            ;;
        video-codec)
            [[ -e /var/lib/bc250-control/video-codec/runtime \
                || -L /var/lib/bc250-control/video-codec/runtime \
                || -e /var/lib/bc250 \
                || -L /var/lib/bc250 \
                || -e /etc/environment.d/90-bc250-video-codec.conf \
                || -L /etc/environment.d/90-bc250-video-codec.conf \
                || -e /etc/profile.d/zz-bc250-video-codec.sh \
                || -L /etc/profile.d/zz-bc250-video-codec.sh \
                || -e /etc/profile.d/90-bc250-video-codec.sh \
                || -L /etc/profile.d/90-bc250-video-codec.sh \
                || -e /etc/atomic-update.conf.d/bc250-video-codec.conf \
                || -L /etc/atomic-update.conf.d/bc250-video-codec.conf ]]
            ;;
        native-mesh)
            [[ -e "$MESH_STATE_DIR/native-mesh" || -L "$MESH_STATE_DIR/native-mesh" \
                || -e "$MESH_STATE_DIR/native-mesh-install-transaction" \
                || -L "$MESH_STATE_DIR/native-mesh-install-transaction" \
                || -e "$R2_COMPAT_DIR/BC250-R2" || -L "$R2_COMPAT_DIR/BC250-R2" ]]
            ;;
        proton)
            [[ -e "$PROTON_COMPAT_DIR/protonge-latest-bc250" \
                || -L "$PROTON_COMPAT_DIR/protonge-latest-bc250" \
                || -e "$PROTON_COMPAT_DIR/.protonge-latest-bc250.bc250-backup" \
                || -L "$PROTON_COMPAT_DIR/.protonge-latest-bc250.bc250-backup" \
                || -e "$PROTON_COMPAT_DIR/.protonge-latest-bc250.bc250-removing" \
                || -L "$PROTON_COMPAT_DIR/.protonge-latest-bc250.bc250-removing" \
                || -e "$PROTON_STATE_DIR/transaction" \
                || -L "$PROTON_STATE_DIR/transaction" \
                || -e "$PROTON_STATE_DIR/removal" \
                || -L "$PROTON_STATE_DIR/removal" ]]
            ;;
        audio)
            compgen -G '/usr/lib/modules/*/updates/amdgpu.ko.zst' >/dev/null \
                || compgen -G '/usr/lib/modules/*/updates/.bc250-audio-fix' >/dev/null \
                || compgen -G '/usr/lib/modules/*/updates/.bc250-metrics-fix' >/dev/null \
                || compgen -G '/usr/lib/modules/*/updates/.bc250-gfx1013-fix' >/dev/null \
                || [[ -e /usr/lib/depmod.d/10-bc250-audio-fix.conf \
                    || -e /usr/lib/depmod.d/10-updates.conf ]]
            ;;
        aic)
            [[ -e /etc/systemd/system/aic8800-modules.service \
                || -e /etc/modprobe.d/aic8800.conf \
                || -e /etc/udev/rules.d/40-aic8800-modeswitch.rules \
                || -e /etc/aic8800-modeswitch-id \
                || -e /etc/usb_modeswitch.d/1111:1111 \
                || -e /etc/atomic-update.conf.d/bc250-aic.conf \
                || -e /var/lib/bc250-control/aic8800/uninstall-pending \
                || -L /etc/systemd/system/multi-user.target.wants/aic8800-modules.service ]] \
                || compgen -G '/usr/lib/modules/*/updates/aic8800/*.ko' >/dev/null
            ;;
        fan)
            [[ -e /etc/systemd/system/nct6687-modules.service \
                || -e /etc/modprobe.d/bc250-nct6687.conf \
                || -e /etc/atomic-update.conf.d/bc250-fan.conf \
                || -e /var/lib/bc250-control/nct6687d/module-options \
                || -e /var/lib/bc250-control/nct6687d/modules \
                || -e /var/lib/bc250-control/helper/nct6687-ensure-module \
                || -L /etc/systemd/system/multi-user.target.wants/nct6687-modules.service ]] \
                || compgen -G '/usr/lib/modules/*/updates/bc250-nct6687/nct6687.ko' >/dev/null
            ;;
        storage)
            [[ -e /var/lib/bc250-control \
                || -e '/etc/systemd/system/var-lib-bc250\x2dcontrol.mount' \
                || -e /etc/systemd/system/bc250-persistence-recovery.service ]]
            ;;
    esac
}

component_state() {
    local component="$1"
    if component_probe "$component"; then
        echo installed
    elif component_has_artifacts "$component"; then
        echo partial
    elif [[ "$component" == storage \
        && -d /home/.steamos/offload/var/lib/bc250-control ]]; then
        echo data-preserved
    else
        echo not-installed
    fi
}

state_badge() {
    case "$1" in
        installed) printf '%s' "${CG}[installed]${C0}" ;;
        partial) printf '%s' "${CY}[partial]${C0}" ;;
        data-preserved) printf '%s' "${CY}[data preserved]${C0}" ;;
        *) printf '%s' "${CD}[not installed]${C0}" ;;
    esac
}

show_status() {
    require_normal_user
    local component state
    for component in "${COMPONENTS[@]}" storage; do
        state=$(component_state "$component")
        printf '%-28s %s\n' "$(component_label "$component"):" "$state"
    done
}

json_quote() {
    local value="$1"
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//$'\n'/\\n}
    value=${value//$'\r'/\\r}
    value=${value//$'\t'/\\t}
    printf '"%s"' "$value"
}

show_status_json() {
    require_normal_user
    local component separator="" i
    local -a components=("${COMPONENTS[@]}" storage) states=()

    # Resolve every probe before emitting output so failures cannot truncate JSON.
    for component in "${components[@]}"; do
        states+=("$(component_state "$component")")
    done

    printf '{"schemaVersion":1,"components":['
    for i in "${!components[@]}"; do
        component=${components[$i]}
        printf '%s{"id":' "$separator"
        json_quote "$component"
        printf ',"label":'
        json_quote "$(component_label "$component")"
        printf ',"state":'
        json_quote "${states[$i]}"
        printf '}'
        separator=,
    done
    printf ']}\n'
}

plan_component() {
    local component="$1" state
    state=$(component_state "$component")
    printf '%s (%s)\n' "$(component_label "$component")" "$state"
    case "$component" in
        trainer) echo "  Remove only the BC250 Trainer user files and its UID-scoped service registration." ;;
        desktop) echo "  Remove the Plasma applet and its registration; remove the shared service only if no frontend remains." ;;
        decky) echo "  Remove the Decky plugin and restart plugin_loader; shared hardware helpers remain." ;;
        coolercontrol) echo "  Stop CoolerControl, restore firmware fan control, and remove its daemon and launcher; preserve profiles." ;;
        cec) echo "  Remove CEC boot, shutdown, and sleep integrations; preserve CEC preferences." ;;
        ac3) echo "  Remove the AC-3 udev and WirePlumber rules and restore the default HDMI stereo profile." ;;
        sleep) echo "  Restore default sleep and power-off integration; preserve upstream settings and logs. Remove before power management." ;;
        power) echo "  Restore stock CPU state, disable tuning and CPU core-unlock persistence, and remove the ACPI override on next boot." ;;
        ram) echo "  Remove the memory utility and TTM boot limit; preserve the profile. The CMOS split is unchanged." ;;
        swap) echo "  Disable toolkit swap boot integration and safely remove its inactive disk swapfile after any required reboot." ;;
        compute) echo "  Restore stock CU dispatch when possible and remove boot integration; preserve the WGP profile and UMR." ;;
        mesh) echo "  Remove the alternate RADV ICD and global user environment generator; preserve build caches." ;;
        helixsr) echo "  Restore every HelixSR-managed game DLL and sidecar from its verified rollback record." ;;
        video-codec) echo "  Remove the verified VA-API driver, shaders, and managed environment selection." ;;
        native-mesh) echo "  Remove BC250 RADV R2 and its private Proton copy; preserve global RADV, prefixes, saves, and the original Proton." ;;
        proton) echo "  Remove only BC-250 GE-Proton; preserve Steam prefixes, game saves, and game data." ;;
        audio) echo "  Restore stock AMDGPU modules for every patched kernel; preserve source and build caches." ;;
        aic) echo "  Disable module repair, unload drivers when possible, and remove installed modules, firmware, and device rules." ;;
        fan) echo "  Restore firmware fan control, unload NCT6687, and remove its module and boot repair integration." ;;
        storage) echo "  Remove the bind mount and recovery infrastructure; preserve the backing directory." ;;
    esac
}

show_plan() {
    require_normal_user
    local requested="${1:-all}" component
    if [[ "$requested" == all ]]; then
        echo "BC-250 uninstall order:"
        for component in "${UNINSTALL_ORDER[@]}"; do
            plan_component "$component"
        done
        plan_component storage
        echo
        echo "Saved tuning profiles, CEC preferences, source/build caches, and persistent backing data will be preserved."
        echo "A reboot may be required to finish restoring stock hardware behavior."
    else
        component_label "$requested" >/dev/null
        plan_component "$requested"
    fi
}

remove_persistence_for() {
    local component="$1" persistence=""
    case "$component" in
        cec|power|ram|swap|compute|aic|fan|coolercontrol) persistence="$component" ;;
        *) return 0 ;;
    esac
    require_script "$PERSISTENCE_SH"
    sudo bash "$PERSISTENCE_SH" remove "$persistence"
}

run_component_uninstall() {
    local component="$1" script rc=0 native=0 flatpak_trainer=0 legacy_trainer=0
    script=$(component_script "$component")
    require_script "$script"
    case "$component" in
        trainer)
            if bash "$script" status >/dev/null 2>&1 \
                || [[ -e "$HOME/.local/libexec/bc250-trainer" \
                    || -e "$HOME/.local/share/applications/io.github.keyboardspecialist.bc250trainer.desktop" \
                    || -e "$HOME/.local/share/icons/hicolor/scalable/apps/io.github.keyboardspecialist.bc250trainer.svg" \
                    || -e "$SERVICE_CLIENT_DIR/trainer.$(id -u)" ]]; then
                native=1
            fi
            require_script "$TRAINER_FLATPAK_SH"
            if bash "$TRAINER_FLATPAK_SH" status >/dev/null 2>&1 \
                || [[ -e "$SERVICE_CLIENT_DIR/trainer-flatpak.$(id -u)" ]] \
                || { command -v flatpak >/dev/null 2>&1 \
                    && flatpak info --user io.github.keyboardspecialist.bc250trainer >/dev/null 2>&1; }; then
                flatpak_trainer=1
            fi
            if [[ -e "$HOME/.local/libexec/bc250-cracktro" \
                || -e "$HOME/.local/share/applications/io.github.keyboardspecialist.bc250cracktro.desktop" \
                || -e "$HOME/.local/share/icons/hicolor/scalable/apps/io.github.keyboardspecialist.bc250cracktro.svg" \
                || -e "$SERVICE_CLIENT_DIR/cracktro.$(id -u)" ]]; then
                legacy_trainer=1
            fi
            if [[ $flatpak_trainer -eq 1 ]]; then
                bash "$TRAINER_FLATPAK_SH" uninstall || rc=$?
            fi
            if [[ $rc -eq 0 && $native -eq 1 ]]; then
                bash "$script" uninstall || rc=$?
            fi
            if [[ $rc -eq 0 && $legacy_trainer -eq 1 ]]; then
                bash "$script" uninstall-legacy || rc=$?
            fi
            [[ $native -eq 1 || $flatpak_trainer -eq 1 || $legacy_trainer -eq 1 ]] \
                || bash "$script" uninstall || rc=$?
            ;;
        native-mesh) bash "$script" uninstall --native-mesh || rc=$? ;;
        helixsr) bash "$script" uninstall --all || rc=$? ;;
        desktop|decky|coolercontrol|cec|mesh|proton|audio|ac3) bash "$script" uninstall || rc=$? ;;
        power|ram|swap|compute|video-codec|aic|fan|storage|sleep) sudo bash "$script" uninstall || rc=$? ;;
        *) die "Unknown component: $component" ;;
    esac
    [[ $rc -eq 0 ]] || return "$rc"
    remove_persistence_for "$component" || return $?
    forget_feature "$component"
}

confirm_component() {
    local component="$1" answer
    show_plan "$component"
    [[ -t 0 && -t 1 ]] || die "Confirmation requires a terminal; use --yes for automation."
    printf '%s' "Remove $(component_label "$component")? [y/N] "
    IFS= read -r answer
    [[ "$answer" =~ ^([yY]|yes|YES)$ ]]
}

confirm_all() {
    local answer
    show_plan all
    [[ -t 0 && -t 1 ]] || die "Confirmation requires a terminal; use --yes for automation."
    echo
    printf '%s' 'Type UNINSTALL ALL to continue: '
    IFS= read -r answer
    [[ "$answer" == "UNINSTALL ALL" ]]
}

uninstall_one() {
    local component="$1" state
    state=$(component_state "$component")
    if [[ ( "$state" == not-installed && "$component" != audio ) \
        || "$state" == data-preserved ]]; then
        log "$(component_label "$component") is not installed."
        forget_feature "$component"
        return 0
    fi
    run_component_uninstall "$component"
    log "Removed $(component_label "$component")."
}

uninstall_all() {
    local component state
    local -a failures=()
    for component in "${UNINSTALL_ORDER[@]}"; do
        state=$(component_state "$component")
        if [[ "$state" == not-installed && "$component" != audio ]]; then
            log "Skipping $(component_label "$component"): not installed."
            continue
        fi
        if ! run_component_uninstall "$component"; then
            failures+=("$component")
            log "Failed to remove $(component_label "$component"); continuing with independent components."
        fi
    done
    if ((${#failures[@]})); then
        printf '[bc250-maintenance] Uninstall incomplete; failed components:' >&2
        printf ' %s' "${failures[@]}" >&2
        printf '\n[bc250-maintenance] Shared storage was not removed.\n' >&2
        return 1
    fi

    require_script "$PERSISTENCE_SH"
    sudo bash "$PERSISTENCE_SH" remove all
    if [[ "$(component_state storage)" != data-preserved \
        && "$(component_state storage)" != not-installed ]]; then
        run_component_uninstall storage
    fi
    log "All installed components were removed. Preserved data can be deleted later with '$SELF purge'."
    forget_feature all
    log "Reboot to complete any pending ACPI, compute, audio, or driver rollback."
}

all_components_removed() {
    local component state
    for component in "${COMPONENTS[@]}"; do
        state=$(component_state "$component")
        [[ "$state" == not-installed ]] || return 1
    done
}

purge_preserved_data() {
    all_components_removed \
        || die "Installed or partial components remain. Run '$SELF uninstall all' first."
    require_script "$STORAGE_SH"
    if sudo test -L /etc/cyan-skillfish-governor-smu; then
        die "Refusing to purge symlinked power settings directory."
    fi
    require_script "$AUDIO_CLEAN_SH"
    # Status cannot inspect SteamOS's inactive root slot without privilege.
    # Re-run the ownership-checked rollback before allowing cache deletion.
    require_script "$AUDIO_SH"
    bash "$AUDIO_SH" uninstall
    bash "$AUDIO_CLEAN_SH" --all --dry-run >/dev/null
    require_script "$MESH_SH"
    bash "$MESH_SH" purge
    sudo bash "$STORAGE_SH" purge --yes

    sudo rm -f -- /etc/bc250-cu-live-manager.conf /etc/bc250-smu-oc.conf
    sudo rm -rf -- /etc/cyan-skillfish-governor-smu

    rm -f -- "$HOME/.config/cecd/config.d/50-bc250.toml" \
        "$HOME/.config/cecd/config.d/99-zz-bc250.toml" \
        "$HOME/.config/bc250-cec.conf"
    rmdir "$HOME/.config/cecd/config.d" "$HOME/.config/cecd" 2>/dev/null || true

    bash "$AUDIO_CLEAN_SH" --all
    [[ ! -L "$PROTON_STATE_DIR" ]] || die "Refusing symlinked GE-Proton state: $PROTON_STATE_DIR"
    rm -rf -- "$PROTON_STATE_DIR"
    rm -rf -- "$SCRIPT_DIR/decky-plugin/out" "$SCRIPT_DIR/decky-plugin/node_modules"
    log "Preserved BC-250 settings, backing data, and reproducible build caches were purged."
    log "The toolkit checkout and shared pnpm installation were retained."
}

tui_show_cursor() {
    if [[ $TUI_CURSOR_HIDDEN -eq 1 ]]; then
        printf '\033[?25h'
        TUI_CURSOR_HIDDEN=0
    fi
}
trap tui_show_cursor EXIT

menu_select() {
    local title="$1"; shift
    local items=("$@") n=$# cur=0 key rest i label badge hint label_width=0
    for i in "${!items[@]}"; do
        IFS='|' read -r label badge hint <<< "${items[$i]}"
        if ((${#label} > label_width)); then label_width=${#label}; fi
    done
    printf '\033[?25l'; TUI_CURSOR_HIDDEN=1
    while true; do
        printf '\033[H\033[2J'
        printf '\r\033[K%s\n' "${CB}${CC}${title}${C0}"
        printf '\033[K%s\n' "${CB}${CC}  CONTROLS  [Up/Down or J/K] Move  [Enter] Select  [Q/Esc] Back${C0}"
        printf '\033[K\n'
        for i in "${!items[@]}"; do
            IFS='|' read -r label badge hint <<< "${items[$i]}"
            if [[ $i -eq $cur ]]; then
                printf '\033[K  %s > %-*s %s %s\n' "${CI}${CB}" "$label_width" "$label" "${C0}" "$badge"
            else
                printf '\033[K     %-*s  %s\n' "$label_width" "$label" "$badge"
            fi
        done
        IFS='|' read -r label badge hint <<< "${items[$cur]}"
        printf '\033[K\n\033[K%s\n' "  ${CD}${hint}${C0}"
        IFS= read -rsn1 key || { tui_show_cursor; return 1; }
        if [[ $key == $'\033' ]]; then
            rest=""; IFS= read -rsn2 -t 0.05 rest || true; key+="$rest"
        fi
        case "$key" in
            $'\033[A'|k) if ((cur > 0)); then cur=$((cur - 1)); else cur=$((n - 1)); fi ;;
            $'\033[B'|j) if ((cur < n - 1)); then cur=$((cur + 1)); else cur=0; fi ;;
            "") MENU_CHOICE=$cur; tui_show_cursor; return 0 ;;
            q|Q|$'\033') tui_show_cursor; return 1 ;;
        esac
    done
}

pause_key() {
    echo
    printf '%s' "${CD}-- press any key to return to maintenance --${C0}"
    IFS= read -rsn1 || true
    printf '\r\033[K'
}

run_menu_action() {
    local rc=0
    echo
    bash "$SELF" "$@" || rc=$?
    if [[ $rc -ne 0 ]]; then
        printf '%s\n' "${CR}${CB}[bc250-maintenance]${C0} action failed (exit $rc)"
    fi
    pause_key
}

maintenance_menu_graph_prepare() {
    require_script "$SCRIPT_DIR/scripts/feature-menu.sh"
    source "$SCRIPT_DIR/scripts/feature-menu.sh"
    bc250_feature_menu_refresh
}

maintenance_menu_graph_badge() {
    case "$1" in
        action__track|action__features) bc250_feature_menu_badge tracking ;;
        action__repair_plan|action__repair) bc250_feature_menu_badge health ;;
        action__status) printf '%s' "${CD}[read only]${C0}" ;;
        action__remove_trainer) state_badge "$(component_state trainer)" ;;
        action__remove_desktop) state_badge "$(component_state desktop)" ;;
        action__remove_decky) state_badge "$(component_state decky)" ;;
        action__remove_coolercontrol) state_badge "$(component_state coolercontrol)" ;;
        action__remove_cec) state_badge "$(component_state cec)" ;;
        action__remove_ac3) state_badge "$(component_state ac3)" ;;
        action__remove_sleep) state_badge "$(component_state sleep)" ;;
        action__remove_power) state_badge "$(component_state power)" ;;
        action__remove_ram) state_badge "$(component_state ram)" ;;
        action__remove_swap) state_badge "$(component_state swap)" ;;
        action__remove_compute) state_badge "$(component_state compute)" ;;
        action__remove_proton) state_badge "$(component_state proton)" ;;
        action__remove_helixsr) state_badge "$(component_state helixsr)" ;;
        action__remove_native_mesh) state_badge "$(component_state native-mesh)" ;;
        action__remove_mesh) state_badge "$(component_state mesh)" ;;
        action__remove_video_codec) state_badge "$(component_state video-codec)" ;;
        action__remove_audio) state_badge "$(component_state audio)" ;;
        action__remove_fan) state_badge "$(component_state fan)" ;;
        action__remove_aic) state_badge "$(component_state aic)" ;;
        action__uninstall_all) printf '%s' "${CR}[destructive]${C0}" ;;
        action__purge) printf '%s' "${CR}[permanent]${C0}" ;;
        *) return 2 ;;
    esac
}

maintenance_menu_graph_activate() {
    case "$1" in
        action__track) run_menu_action track ;;
        action__features) run_menu_action features ;;
        action__repair_plan) run_menu_action repair-plan ;;
        action__repair) run_menu_action repair ;;
        action__status) run_menu_action status ;;
        action__remove_trainer) run_menu_action uninstall trainer ;;
        action__remove_desktop) run_menu_action uninstall desktop ;;
        action__remove_decky) run_menu_action uninstall decky ;;
        action__remove_coolercontrol) run_menu_action uninstall coolercontrol ;;
        action__remove_cec) run_menu_action uninstall cec ;;
        action__remove_ac3) run_menu_action uninstall ac3 ;;
        action__remove_sleep) run_menu_action uninstall sleep ;;
        action__remove_power) run_menu_action uninstall power ;;
        action__remove_ram) run_menu_action uninstall ram ;;
        action__remove_swap) run_menu_action uninstall swap ;;
        action__remove_compute) run_menu_action uninstall compute ;;
        action__remove_proton) run_menu_action uninstall proton ;;
        action__remove_helixsr) run_menu_action uninstall helixsr ;;
        action__remove_native_mesh) run_menu_action uninstall native-mesh ;;
        action__remove_mesh) run_menu_action uninstall mesh ;;
        action__remove_video_codec) run_menu_action uninstall video-codec ;;
        action__remove_audio) run_menu_action uninstall audio ;;
        action__remove_fan) run_menu_action uninstall fan ;;
        action__remove_aic) run_menu_action uninstall aic ;;
        action__uninstall_all) run_menu_action uninstall all ;;
        action__purge) run_menu_action purge ;;
        *) die "Unknown generated maintenance menu target: $1" ;;
    esac
    bc250_feature_menu_refresh
}

# BEGIN GENERATED MAINTENANCE MENUS
# Generated from menus/maintenance.mmd by scripts/generate-menus.py.
# Do not edit this region directly.
maintenance_menu_graph_render() {
    local menu_id="$1" title target badge
    if declare -F maintenance_menu_graph_prepare >/dev/null; then maintenance_menu_graph_prepare "$menu_id"; fi
    while true; do
        local items=() targets=() badges=()
        case "$menu_id" in
            menu__root)
                title="BC-250 installed components"
                if ! badge=$(maintenance_menu_graph_badge action__status read_only); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__status"
                fi
                items+=("Show component inventory|${badge}|Inspect installed, partial, and preserved-data state.")
                targets+=("action__status")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__track install); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__track"
                fi
                items+=("Refresh feature tracking|${badge}|Update the local record of installed components and TTM settings; changes are also tracked automatically.")
                targets+=("action__track")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__features read_only); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__features"
                fi
                items+=("Show tracked features|${badge}|Read the local feature journal.")
                targets+=("action__features")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__repair_plan read_only); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__repair_plan"
                fi
                items+=("Check tracked feature health|${badge}|Read-only checks; separate repairs, reboot, administrator verification and manual-only review.")
                targets+=("action__repair_plan")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__repair install); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__repair"
                fi
                items+=("Repair tracked features|${badge}|Verify and repair supported tracked components; never replay unlocks, CMOS writes, tuning or game DLL injection.")
                targets+=("action__repair")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_trainer cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_trainer"
                fi
                items+=("Remove BC250 Trainer|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_trainer")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_desktop cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_desktop"
                fi
                items+=("Remove Plasma desktop control|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_desktop")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_decky cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_decky"
                fi
                items+=("Remove Decky plugin|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_decky")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_coolercontrol cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_coolercontrol"
                fi
                items+=("Remove CoolerControl|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_coolercontrol")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_cec cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_cec"
                fi
                items+=("Remove CEC integration|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_cec")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_ac3 cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_ac3"
                fi
                items+=("Remove HDMI AC-3 surround encoding|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_ac3")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_sleep cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_sleep"
                fi
                items+=("Remove BC-250 Sleep|${badge}|Restore default sleep and shutdown before removing shared power management.")
                targets+=("action__remove_sleep")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_power cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_power"
                fi
                items+=("Remove Power management / CPU core unlock|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_power")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_ram cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_ram"
                fi
                items+=("Remove RAM / VRAM split|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_ram")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_swap cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_swap"
                fi
                items+=("Remove Compressed swap|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_swap")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_compute cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_compute"
                fi
                items+=("Remove GPU compute-unit unlock|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_compute")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_proton cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_proton"
                fi
                items+=("Remove BC-250 GE-Proton|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_proton")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_helixsr cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_helixsr"
                fi
                items+=("Remove HelixSR game installs|${badge}|Restore every HelixSR-managed game DLL and sidecar from its verified rollback record.")
                targets+=("action__remove_helixsr")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_native_mesh cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_native_mesh"
                fi
                items+=("Remove BC250 RADV R2|${badge}|Remove R2 and its private Proton copy while preserving prefixes, saves, and global RADV.")
                targets+=("action__remove_native_mesh")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_mesh cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_mesh"
                fi
                items+=("Remove Mesa / RADV async compute|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_mesh")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_video_codec cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_video_codec"
                fi
                items+=("Remove VA-API video codec|${badge}|Remove the verified compute codec and restore stock VA-API selection.")
                targets+=("action__remove_video_codec")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_audio cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_audio"
                fi
                items+=("Remove AMDGPU kernel fixes|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_audio")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_fan cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_fan"
                fi
                items+=("Remove NCT6687 fan-control driver|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_fan")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__remove_aic cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__remove_aic"
                fi
                items+=("Remove AIC8800 WiFi / Bluetooth|${badge}|Review the plan and remove only this component.")
                targets+=("action__remove_aic")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__uninstall_all cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__uninstall_all"
                fi
                items+=("Uninstall all components|${badge}|Restore stock behavior and remove all integrations; preserve settings and data.")
                targets+=("action__uninstall_all")
                badges+=("$badge")
                if ! badge=$(maintenance_menu_graph_badge action__purge cleanup); then badge=; fi
                if [[ "$badge" == *"|"* || "$badge" == *$'\n'* ]]; then
                    die "Invalid generated menu badge: action__purge"
                fi
                items+=("Purge preserved data|${badge}|After uninstall, delete profiles, backing data, and reproducible build caches.")
                targets+=("action__purge")
                badges+=("$badge")
                ;;
            *) die "Unknown generated maintenance menu ID: $menu_id" ;;
        esac
        if [[ "$title" == *"|"* || "$title" == *[[:cntrl:]]* ]]; then
            die "Invalid generated maintenance menu title"
        fi
        menu_select "$title" "${items[@]}" || { echo; return 0; }
        target=${targets[$MENU_CHOICE]}
        if [[ "$target" == menu__* ]]; then
            maintenance_menu_graph_render "$target"
        else
            maintenance_menu_graph_activate "$target" "${badges[$MENU_CHOICE]}"
        fi
    done
}

maintenance_menu_graph_open() {
    case "${1:-root}" in
        root) maintenance_menu_graph_render menu__root ;;
        *) return 2 ;;
    esac
}

# END GENERATED MAINTENANCE MENUS

cmd_menu() {
    require_normal_user
    [[ -t 0 && -t 1 ]] || die "The maintenance menu requires an interactive terminal."
    maintenance_menu_graph_open root
}

cmd_help() {
    cat << EOF
Usage: $0 {menu|status|status-json|plan [COMPONENT|all]|uninstall COMPONENT|all [--yes]|purge [--yes]|help}
       $0 {track|features|repair-plan [COMPONENT|all]|repair [COMPONENT|all] [--yes]|forget COMPONENT|all --yes}

Components: trainer, desktop, decky, coolercontrol, cec, ac3, sleep, power, ram, swap, compute, proton, helixsr, native-mesh, video-codec, mesh, audio, fan, aic, storage

  status                 Show lifecycle state for every component.
  status-json            Emit versioned JSON lifecycle state for automation.
  track                  Remember locally observed features and verified TTM settings.
  features               Show the local feature journal (JSON); no telemetry.
  repair-plan [COMPONENT|all]  Read-only health/repair plan for tracked features.
  repair [COMPONENT|all]  Confirm and repair supported damaged tracked features.
  forget COMPONENT --yes Stop tracking without uninstalling anything.
  plan [COMPONENT|all]   Describe removals and preserved data without changing anything.
  uninstall COMPONENT    Restore stock behavior and remove one component.
  uninstall all          Remove components in dependency-safe order, then remove storage infrastructure.
  purge                  Permanently delete preserved profiles, backing data, and build caches.

Uninstall preserves settings and persistent data by default. Destructive commands
prompt for confirmation; --yes is available for explicit noninteractive automation.
Mutations are tracked automatically; track can discover older installations.
Missing pieces do not erase remembered use after OS updates. Repairs
never replay CMOS writes, CPU/GPU unlocks, overclocks or game DLL injection.
Manual/blocked pieces are reported, not silently treated as repaired.
EOF
}

show_purge_plan() {
    cat << EOF
Purge permanently deletes preserved BC-250 data:
  - tuning and compute profiles under /etc
  - CEC preferences under $HOME/.config
  - persistent backing data under /home/.steamos/offload/var/lib/bc250-control
  - reproducible AMDGPU and Decky build caches in this checkout
  - toolkit-created Mesa / RADV build and downloaded upstream patch
  - prepared HelixSR payload and download cache after all rollback records are removed
  - GE-Proton transaction metadata (Steam prefixes and saves remain untouched)

The toolkit checkout and shared pnpm installation are retained. Purge is only
allowed after every installed or partial component has been removed.
EOF
}

require_normal_user
case "${1:-menu}" in
    track|features|repair-plan|repair|forget) feature_recovery "$@" ;;
    menu) (($# <= 1)) || die "Usage: $0 menu"; cmd_menu ;;
    status) (($# == 1)) || die "Usage: $0 status"; show_status ;;
    status-json) (($# == 1)) || die "Usage: $0 status-json"; show_status_json ;;
    plan)
        (($# <= 2)) || die "Usage: $0 plan [COMPONENT|all]"
        show_plan "${2:-all}"
        ;;
    uninstall)
        if [[ $# -ne 2 && !( $# -eq 3 && ${3:-} == --yes ) ]]; then
            die "Usage: $0 uninstall COMPONENT|all [--yes]"
        fi
        if [[ "$2" == all ]]; then
            [[ "${3:-}" == --yes ]] || confirm_all || { log "Cancelled."; exit 0; }
            uninstall_all
        else
            component_label "$2" >/dev/null
            [[ "${3:-}" == --yes ]] || confirm_component "$2" || { log "Cancelled."; exit 0; }
            uninstall_one "$2"
        fi
        ;;
    purge)
        if [[ $# -ne 1 && !( $# -eq 2 && ${2:-} == --yes ) ]]; then
            die "Usage: $0 purge [--yes]"
        fi
        if [[ "${2:-}" != --yes ]]; then
            [[ -t 0 && -t 1 ]] || die "Confirmation requires a terminal; use --yes for automation."
            show_purge_plan
            printf '%s' 'Type PURGE DATA to permanently delete preserved data: '
            IFS= read -r answer
            [[ "$answer" == "PURGE DATA" ]] || { log "Cancelled."; exit 0; }
        fi
        purge_preserved_data
        ;;
    help|-h|--help) (($# == 1)) || die "Usage: $0 help"; cmd_help ;;
    *) cmd_help >&2; exit 1 ;;
esac
