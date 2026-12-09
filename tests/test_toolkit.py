import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.menu_graph import parse


ROOT = Path(__file__).resolve().parents[1]
TOOLKIT = ROOT / "bc250-toolkit.sh"


class ToolkitTests(unittest.TestCase):
    def test_help_lists_components_and_user_privilege_model(self):
        result = subprocess.run(
            ["bash", str(TOOLKIT), "help"],
            check=True,
            capture_output=True,
            text=True,
        )
        for command in (
            "setup",
            "auto-base-installation",
            "graphics-setup",
            "status",
            "drivers",
            "unlocks",
            "storage-updates",
            "interfaces",
            "power",
            "ram",
            "swap",
            "compute",
            "cpu-unlock",
            "cec",
            "audio-output",
            "hdmi-ac3-enable",
            "hdmi-ac3-revert",
            "storage",
            "persistence",
            "wifi",
            "wifi-backend",
            "fan-driver",
            "amdgpu",
            "amdgpu-clean",
            "scheduler-policy",
            "kfd-runlist",
            "radv",
            "video-codec",
            "video-codec-status",
            "video-codec-test",
            "video-codec-install",
            "video-codec-remove",
            "proton",
            "proton-install",
            "proton-update",
            "proton-status",
            "proton-uninstall",
            "audio",
            "mesh",
            "directmesh-install",
            "helixsr-prepare",
            "helixsr-payload-status",
            "helixsr-install",
            "helixsr-uninstall",
            "decky",
            "coolercontrol",
            "manage",
            "inventory-json",
            "action OPERATION_ID",
        ):
            self.assertIn(command, result.stdout)
        self.assertIn("logged-in Deck user, not with sudo", result.stdout)
        self.assertIn("Compatibility aliases: audio (amdgpu), mesh (radv)", result.stdout)
        self.assertIn("graphics-setup [--replace-unmanaged]", result.stdout)
        self.assertIn("native-mesh-remove", result.stdout)
        self.assertIn("amd_fidelityfx_upscaler_dx12.dll", result.stdout)
        self.assertIn("amd_fidelityfx_dx12.dll", result.stdout)
        self.assertIn("anti-cheat games", result.stdout)

    def test_graphics_setup_without_option_does_not_expand_missing_argument(self):
        result = subprocess.run(
            ["bash", str(TOOLKIT), "graphics-setup"],
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("unbound variable", result.stderr)
        self.assertIn("requires an interactive terminal", result.stderr)

    def test_readme_documents_pinned_user_local_helixsr(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/lonewolf0622/HelixSR", readme)
        self.assertIn("HelixSR v2.0.0", readme)
        self.assertIn("--latest", readme)
        self.assertIn("amd_fidelityfx_upscaler_dx12.dll", readme)
        self.assertIn("amd_fidelityfx_dx12.dll", readme)
        self.assertIn("generated NVIDIA-derived", readme)
        self.assertIn("not redistributed", readme)
        self.assertIn("non-anti-cheat games", readme)

    def test_main_menu_groups_related_workflows(self):
        source = TOOLKIT.read_text(encoding="utf-8")
        graph = parse(ROOT / "menus/toolkit.mmd")
        root_labels = [node.title for node in graph.choices(graph.root.id)]
        self.assertEqual(
            [
                "Auto Base Toolkit Installation",
                "Toolkit Update",
                "Manual Guided Setup",
                "Core System",
                "Power & Thermals",
                "Graphics Stack",
                "Hardware Unlocks",
                "Devices & Connectivity",
                "Control Interfaces",
                "Maintenance & Recovery",
                "System Health",
            ],
            root_labels,
        )
        self.assertRegex(
            (ROOT / "VERSION").read_text(encoding="utf-8").strip(),
            r"^v\d+\.\d+\.\d+$",
        )
        self.assertIn("menu_graph_render menu__cmd_menu", source)
        self.assertIn(
            "action__auto_base_installation) run_menu_action auto-base-installation",
            source,
        )
        self.assertIn(
            "action__toolkit_update) run_toolkit_update_menu_action",
            source,
        )
        self.assertIn("check_toolkit_update || true", source)
        self.assertIn("action__system_health) run_menu_action status", source)
        self.assertIn("bc250-proton.sh", source)
        self.assertNotIn("Mesh shaders (per game)", source)

        guided = graph.choices("menu__cmd_guided_setup_menu")
        guided_ids = {node.id for node in guided}
        self.assertTrue(all(node.kind in {"action", "child"} for node in guided))
        self.assertIn("child__compute", guided_ids)
        self.assertIn("child__cpu_unlock", guided_ids)
        self.assertIn("action__amdgpu", guided_ids)
        self.assertIn("child__power_foundation", guided_ids)
        self.assertIn("child__ram", guided_ids)
        self.assertIn("action__graphics_setup", guided_ids)
        self.assertNotIn("child__storage", guided_ids)

        unlock_ids = {node.id for node in graph.choices("menu__cmd_unlocks_menu")}
        self.assertEqual({"child__compute", "child__cpu_unlock"}, unlock_ids)
        device_ids = {node.id for node in graph.choices("menu__cmd_devices_menu")}
        self.assertIn("menu__cmd_audio_menu", device_ids)
        self.assertIn("child__cec", device_ids)
        self.assertIn("menu__cmd_wifi_backend_menu", device_ids)
        self.assertEqual(
            {
                "action__wifi_backend_status",
                "action__wifi_backend_iwd",
                "action__wifi_backend_wpa",
                "action__wifi_backend_lock_iwd",
                "action__wifi_backend_lock_wpa",
                "action__wifi_backend_unlock",
            },
            {node.id for node in graph.choices("menu__cmd_wifi_backend_menu")},
        )
        interface_ids = {node.id for node in graph.choices("menu__cmd_interfaces_menu")}
        self.assertIn("action__coolercontrol", interface_ids)
        self.assertIn("action__trainer", interface_ids)

        graphics_ids = {node.id for node in graph.choices("menu__cmd_graphics_menu")}
        self.assertIn("menu__cmd_video_codec_menu", graphics_ids)
        self.assertEqual(
            {
                "action__video_codec_status",
                "action__video_codec_install",
                "action__video_codec_remove",
            },
            {node.id for node in graph.choices("menu__cmd_video_codec_menu")},
        )

        self.assertIn("amdgpu|audio)", source)
        self.assertIn("radv|mesh)", source)
        self.assertIn('python3 "$TRAINER_RELEASE_INSTALLER"', source)
        self.assertNotIn('bash "$TRAINER_INSTALL_SH" install', source)

        mesh_graph = parse(ROOT / "menus/mesh-shader.mmd")
        self.assertIn(
            "menu__helixsr",
            {node.id for node in mesh_graph.choices(mesh_graph.root.id)},
        )
        self.assertEqual(
            {
                "action__helixsr_status",
                "action__helixsr_prepare",
                "action__helixsr_prepare_latest",
                "action__helixsr_install",
                "action__helixsr_uninstall",
            },
            {node.id for node in mesh_graph.choices("menu__helixsr")},
        )
        helix_text = (ROOT / "menus/mesh-shader.mmd").read_text(encoding="utf-8")
        self.assertIn("NVIDIA-derived files are not redistributed", helix_text)
        self.assertIn("anti-cheat games", helix_text)

    def test_dense_component_menus_are_grouped_by_intent(self):
        power = (ROOT / "bc250-power.sh").read_text(encoding="utf-8")
        power_menu = power[power.index("cmd_menu() {") : power.index("cmd_help() {")]
        power_graph = parse(ROOT / "menus/power.mmd")
        self.assertEqual(
            [
                "Status overview",
                "Power foundation",
                "GPU performance tuning",
                "CPU performance & security",
                "Full help",
            ],
            [node.title for node in power_graph.choices(power_graph.root.id)],
        )
        self.assertIn("Step 1 - ACPI fix: CPU idle + scaling", {
            node.title for node in power_graph.choices("menu__foundation")
        })
        self.assertIn('exec sudo "$0" menu "$entry"', power_menu)

        cec = (ROOT / "bc250-cec.sh").read_text(encoding="utf-8")
        cec_graph = parse(ROOT / "menus/cec.mmd")
        self.assertEqual(
            [
                "Status overview",
                "Setup & automation",
                "Everyday controls",
                "Diagnostics & recovery",
                "Full help",
            ],
            [node.title for node in cec_graph.choices(cec_graph.root.id)],
        )
        self.assertIn('echo "  boot wake mode: $mode"', cec)
        controls = {node.id for node in cec_graph.choices("menu__controls")}
        self.assertIn("action__switch", controls)
        self.assertIn("action__switch) run_action cmd_switch", cec)

        toolkit = TOOLKIT.read_text(encoding="utf-8")
        guided = toolkit[
            toolkit.index("cmd_guided_setup_menu() {") : toolkit.index("cmd_drivers_menu() {")
        ]
        self.assertNotIn("start_sudo_session", guided)

    def test_trainer_toolkit_uses_semantic_setup_groups(self):
        page = (ROOT / "trainer/qml/pages/ToolkitPage.qml").read_text(
            encoding="utf-8"
        )
        controller = (ROOT / "trainer/src/ToolkitController.cpp").read_text(
            encoding="utf-8"
        )
        self.assertIn('property string category: "FOUNDATION"', page)
        self.assertIn(
            '["FOUNDATION", "PERFORMANCE", "DEVICES", "INTERFACES", "ALL"]',
            page,
        )
        self.assertIn('title: "POWER FOUNDATION"', page)
        self.assertIn('title: "GPU CU PREREQUISITES"', page)
        self.assertIn("Automatic infrastructure", page)
        self.assertNotIn("Start here: home-backed storage", page)
        self.assertIn("test-starts the GPU governor", page)
        self.assertIn("Build UMR only", page)
        self.assertIn("./bc250-toolkit.sh power", controller)
        self.assertIn("Live routing, stability testing", controller)

    def test_shell_menus_are_anchored_and_status_aligned(self):
        menu_scripts = (
            "bc250-toolkit.sh",
            "bc250-power.sh",
            "bc250-cec.sh",
            "bc250-40cu.sh",
            "bc250-ram-split.sh",
            "bc250-swap.sh",
            "bc250-storage.sh",
            "bc250-update-persistence.sh",
            "bc250-mesh-shader.sh",
            "bc250-maintenance.sh",
        )
        for relative in menu_scripts:
            with self.subTest(script=relative):
                source = (ROOT / relative).read_text(encoding="utf-8")
                menu = source[source.index("menu_select() {") :]
                self.assertIn("label_width=0", menu)
                self.assertIn("${#label} > label_width", menu)
                self.assertIn("\\033[H\\033[2J", menu)
                self.assertIn("%-*s", menu)
                self.assertIn("CONTROLS  [Up/Down or J/K] Move", menu)
                self.assertIn("[Enter] Select", menu)
                self.assertIn("[Q/Esc]", menu)
                self.assertIn("${CB}${CC}", menu)
                self.assertNotIn("drawn=", menu)
                self.assertNotIn("\\033[%dA", menu)

        toolkit = TOOLKIT.read_text(encoding="utf-8")
        menu = toolkit[toolkit.index("menu_select() {") : toolkit.index("pause_key() {")]
        self.assertIn("exit_label=back", menu)
        self.assertIn("exit_label=quit", menu)
        self.assertIn("${exit_label^}", menu)

    def test_main_menu_keeps_sudo_alive_and_revokes_it_on_exit(self):
        source = TOOLKIT.read_text(encoding="utf-8")
        sudo_session = source[
            source.index("toolkit_cleanup() {") : source.index("require_script() {")
        ]
        main_menu = source[source.index("cmd_menu() {") : source.index("cmd_help() {")]

        self.assertIn("trap toolkit_cleanup EXIT", sudo_session)
        self.assertIn("sudo -v", sudo_session)
        self.assertIn("sudo -n -v", sudo_session)
        self.assertIn("sudo -n -k", sudo_session)
        self.assertIn('kill "$SUDO_KEEPALIVE_PID"', sudo_session)
        self.assertIn('wait "$SUDO_KEEPALIVE_PID"', sudo_session)
        self.assertIn("start_sudo_session", main_menu)

    def test_scheduler_policy_toggle_uses_guarded_boot_config_lifecycle(self):
        source = TOOLKIT.read_text(encoding="utf-8")
        toggle = source[
            source.index("scheduler_policy_badge() {") : source.index("install_decky() {")
        ]

        self.assertIn('bash "$AMDGPU_BOOT_CONFIG_SH" configured', toggle)
        self.assertIn('bash "$AMDGPU_BOOT_CONFIG_SH" active', toggle)
        self.assertIn('bash "$AMDGPU_BOOT_CONFIG_SH" present', toggle)
        self.assertIn('sudo bash "$AMDGPU_BOOT_CONFIG_SH" install', toggle)
        self.assertIn('sudo bash "$AMDGPU_BOOT_CONFIG_SH" policy-remove', toggle)
        self.assertIn('sudo bash "$AMDGPU_BOOT_CONFIG_SH" runlist-install', toggle)
        self.assertIn('sudo bash "$AMDGPU_BOOT_CONFIG_SH" runlist-remove', toggle)
        self.assertIn("kfd_runlist_supported", toggle)
        self.assertIn('bash "$MESH_SHADER_SH" status-json', toggle)
        self.assertIn('json_field "$radv_json" kernelReady', toggle)
        self.assertIn("before enabling amdgpu.sched_policy=2", toggle)
        self.assertIn("Scheduler policy state is incomplete", toggle)
        self.assertIn("cannot coexist with sched_policy=2", source)

    def test_decky_install_bootstraps_loader_before_plugin_dependencies(self):
        installer = (ROOT / "decky-plugin/install.sh").read_text(encoding="utf-8")
        install_plugin = installer[installer.index("install_plugin() {") :]

        self.assertIn(
            "https://github.com/SteamDeckHomebrew/decky-installer/"
            "releases/download/$DECKY_INSTALLER_VERSION/install_release.sh",
            installer,
        )
        self.assertIn("systemctl cat plugin_loader.service", installer)
        self.assertIn('DECKY_INSTALLER_VERSION="v1.10.0"', installer)
        self.assertIn('DECKY_MIN_VERSION="3.3.1"', installer)
        self.assertIn('sudo bash "$PNPM_DOWNLOAD"', installer)
        self.assertIn("Decky installer checksum mismatch", installer)
        self.assertNotIn("install_release.sh | sh", installer)
        self.assertLess(
            install_plugin.index("ensure_decky_loader"),
            install_plugin.index("ensure_build_toolchain"),
        )

    def test_decky_root_helper_uses_explicit_smu_patch_allowlist(self):
        installer = (ROOT / "decky-plugin/install.sh").read_text(encoding="utf-8")

        for expected in (
            "0001-transaction-level-flock.patch",
            "0002-steamos-stress-fallback.patch",
            "0003-atomic-config-write.patch",
            "0004-time-based-mailbox-timeout.patch",
            "README.md",
            "bc250_detect.py",
            "stress_helper.py",
            "transport.py",
            "mailbox.py",
            "api.py",
        ):
            self.assertIn(f'"$SRC_DIR/../smu-oc-patches/{expected}"', installer)
        self.assertIn(
            'sudo install -m 0644 "${SMU_PATCH_SOURCES[@]}"', installer
        )
        self.assertNotIn('smu-oc-patches/*', installer)

    def make_action_environment(self, root):
        toolkit = root / TOOLKIT.name
        shutil.copy2(TOOLKIT, toolkit)
        call_log = root / "calls"
        bindir = root / "bin"
        bindir.mkdir()
        (bindir / "sudo").write_text(
            "#!/usr/bin/env bash\n"
            "printf 'sudo' >> \"$CALL_LOG\"\n"
            "for argument; do printf '|%s' \"$argument\" >> \"$CALL_LOG\"; done\n"
            "printf '|machine=%s\\n' \"${BC250_TOOLKIT_MACHINE:-}\" >> \"$CALL_LOG\"\n",
            encoding="utf-8",
        )
        (bindir / "sudo").chmod(0o755)

        scripts = (
            "bc250-storage.sh",
            "bc250-power.sh",
            "bc250-ram-split.sh",
            "bc250-swap.sh",
            "bc250-40cu.sh",
            "bc250-cec.sh",
            "bc250-update-persistence.sh",
            "bc250-mesh-shader.sh",
            "bc250-helixsr.sh",
            "video-codec/bc250-video-codec.sh",
            "bc250-maintenance.sh",
            "aic8800/steamdeck-setup.sh",
            "nct6687d/steamdeck-setup.sh",
            "bc250-audio-fix/patch-driver.sh",
            "bc250-audio-fix/clean.sh",
            "hdmi-ac3/hdmi-ac3.sh",
            "bc250-proton.sh",
            "decky-plugin/install.sh",
            "desktop-control/install.sh",
            "coolercontrol/install.sh",
        )
        for relative in scripts:
            script = root / relative
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(
                "#!/usr/bin/env bash\n"
                + ('if [[ "${1:-}" == track ]]; then echo track >> "$TRACK_LOG"; exit 0; fi\n'
                   if relative == "bc250-maintenance.sh" else "")
                + f"printf '{relative}' >> \"$CALL_LOG\"\n"
                "for argument; do printf '|%s' \"$argument\" >> \"$CALL_LOG\"; done\n"
                "printf '|machine=%s\\n' \"${BC250_TOOLKIT_MACHINE:-}\" >> \"$CALL_LOG\"\n",
                encoding="utf-8",
            )

        env = os.environ.copy()
        env["PATH"] = f"{bindir}:{env['PATH']}"
        env["CALL_LOG"] = str(call_log)
        env["TRACK_LOG"] = str(root / "tracking-calls")
        return toolkit, call_log, env

    def test_mutating_dispatch_snapshots_features_before_and_after_but_reads_do_not(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, call_log, env = self.make_action_environment(Path(directory))
            subprocess.run(["bash", str(toolkit), "action", "ram-install"],
                           check=True, capture_output=True, text=True, env=env)
            tracking = Path(env["TRACK_LOG"])
            self.assertEqual(tracking.read_text().splitlines(), ["track", "track"])
            tracking.unlink()
            subprocess.run(["bash", str(toolkit), "helixsr-payload-status"],
                           check=True, capture_output=True, text=True, env=env)
            self.assertFalse(tracking.exists())

    def make_inventory_environment(self, root):
        toolkit = root / TOOLKIT.name
        maintenance = root / "bc250-maintenance.sh"
        shutil.copy2(TOOLKIT, toolkit)
        shutil.copy2(ROOT / "bc250-maintenance.sh", maintenance)

        probes = {
            "bc250-power.sh": ("installed", 0),
            "bc250-ram-split.sh": ("installed", 0),
            "bc250-swap.sh": ("installed", 0),
            "bc250-sleep.sh": ("installed", 0),
            "bc250-40cu.sh": ("installed", 0),
            "bc250-cec.sh": ("installed", 1),
            "bc250-storage.sh": ("installed", 0),
            "bc250-mesh-shader.sh": ("status", 0),
            "bc250-proton.sh": ("status", 0),
            "video-codec/bc250-video-codec.sh": ("status", 0),
            "aic8800/steamdeck-setup.sh": ("status", 0),
            "nct6687d/steamdeck-setup.sh": ("status", 0),
            "bc250-audio-fix/patch-driver.sh": ("status", 0),
            "hdmi-ac3/hdmi-ac3.sh": ("status", 0),
            "decky-plugin/install.sh": ("status", 1),
            "desktop-control/install.sh": ("status", 0),
            "coolercontrol/install.sh": ("status", 0),
            "trainer/install.sh": ("status", 0),
            "trainer/install-flatpak.sh": ("status", 1),
        }
        for relative, (probe, result) in probes.items():
            script = root / relative
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(
                "#!/usr/bin/env bash\n"
                f"[[ \"${{1:-}}\" == {probe} ]] || exit 2\n"
                f"exit {result}\n",
                encoding="utf-8",
            )

        home = root / "home"
        cec_artifact = home / ".config/systemd/user/bc250-cec-boot-wake.service"
        cec_artifact.parent.mkdir(parents=True)
        cec_artifact.touch()
        env = os.environ.copy()
        env["HOME"] = str(home)
        return toolkit, env

    def make_status_environment(self, root, amdgpu_state):
        toolkit = root / TOOLKIT.name
        shutil.copy2(TOOLKIT, toolkit)
        bindir = root / "bin"
        bindir.mkdir()
        sudo = bindir / "sudo"
        sudo.write_text(
            "#!/usr/bin/env bash\n"
            "[[ \"${1:-}\" == -v ]] && exit 0\n"
            "export BC250_TEST_ELEVATED=1\n"
            "exec \"$@\"\n",
            encoding="utf-8",
        )
        sudo.chmod(0o755)
        systemctl = bindir / "systemctl"
        systemctl.write_text(
            "#!/usr/bin/env bash\n"
            "case \"$*\" in\n"
            "  'is-enabled cyan-skillfish-governor-smu.service') printf '%s\\n' enabled ;;\n"
            "  'is-active cyan-skillfish-governor-smu.service') printf '%s\\n' active ;;\n"
            "  'is-enabled bc250-smu-oc.service') printf '%s\\n' \"${CPU_OC_ENABLED:-disabled}\" ;;\n"
            "  'is-active bc250-smu-oc.service') printf '%s\\n' \"${CPU_OC_ACTIVE:-inactive}\" ;;\n"
            "  *) printf '%s\\n' inactive; exit 3 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        systemctl.chmod(0o755)
        scripts = (
            "bc250-storage.sh",
            "bc250-power.sh",
            "bc250-ram-split.sh",
            "bc250-swap.sh",
            "bc250-sleep.sh",
            "bc250-cec.sh",
            "bc250-update-persistence.sh",
            "bc250-wifi-backend.sh",
        )
        for relative in scripts:
            script = root / relative
            if relative == "bc250-power.sh":
                content = (
                    "#!/usr/bin/env bash\n"
                    "if [[ \"$*\" == \"cpu-unlock status\" ]]; then\n"
                    "  printf '%s\\n' '  automatic unlock: disabled'\n"
                    "  printf '%s\\n' 'CPU topology: 6 cores / 12 threads (locked)'\n"
                    "  printf '%s\\n' 'unlock attempt/reboot guard: clear'\n"
                    "else\n"
                    "  printf '%s\\n' '  saved freq setting (reapplied at boot): MODE=range A=1000 B=1850 '\n"
                    "  printf '%s\\n' '  max MHz: config=1500 initial=1500 current=1500'\n"
                    "  printf '%s\\n' '  governor: schedutil'\n"
                    "  printf '%s\\n' '  CPU OC boot profile: 3800 MHz @ 1150 mV; 90 C limit'\n"
                    "fi\n"
                )
            elif relative == "bc250-wifi-backend.sh":
                content = (
                    "#!/usr/bin/env bash\n"
                    '[[ "$*" == status && ${BC250_TEST_ELEVATED:-0} != 1 ]] || exit 2\n'
                    "printf '%s\\n' \"${WIFI_HEALTH_OUTPUT:-[bc250-wifi] Effective backend: iwd\n"
                    "[bc250-wifi] Backend lock: unlocked (Steam may change the backend)\n"
                    "[bc250-wifi] Active Wi-Fi services: iwd}\"\n"
                    'exit "${WIFI_HEALTH_RC:-0}"\n'
                )
            elif relative == "bc250-sleep.sh":
                content = (
                    "#!/usr/bin/env bash\n"
                    "printf '%s\\n' \"${SLEEP_HEALTH_OUTPUT:-state: not-installed}\"\n"
                    'exit "${SLEEP_HEALTH_RC:-1}"\n'
                )
            elif relative == "bc250-swap.sh":
                content = (
                    "#!/usr/bin/env bash\n"
                    "printf '%s\\n' '  configured: zram' '  runtime: zram+disk' "
                    "'  capacity: 24576 MiB active (all swap devices)' "
                    "'  disk size: 16 GiB configured (toolkit-managed)' "
                    "'  swappiness: 150' '  swappiness configured: 150'\n"
                )
            elif relative == "bc250-cec.sh":
                content = (
                    "#!/usr/bin/env bash\n"
                    "case \"${1:-}\" in\n"
                    "  status)\n"
                    "    printf '%s\\n' '/dev/cec0: present'\n"
                    "    printf '%s\\n' 'cecd.service: active'\n"
                    "    printf '%s\\n' 'aggregate integration: installed'\n"
                    "    printf '%s\\n' 'poweroff standby unit: enabled'\n"
                    "    printf '%s\\n' 'boot wake unit (user): enabled'\n"
                    "    printf '%s\\n' 'boot wake mode: polite'\n"
                    "    ;;\n"
                    "  scan)\n"
                    "    printf '%s\\n' 'physical      LA  role                 OSD name         vendor     power'\n"
                    "    printf '%s\\n' '0.0.0.0       0   TV                   Living Room TV   0x123456   on'\n"
                    "    printf '%s\\n' '  1.0.0.0     4   Playback Device      BC-250           -          (this device)'\n"
                    "    ;;\n"
                    "  *) exit 2 ;;\n"
                    "esac\n"
                )
            else:
                content = "#!/usr/bin/env bash\nexit 0\n"
            script.write_text(content, encoding="utf-8")
        audio = root / "bc250-audio-fix/patch-driver.sh"
        audio.parent.mkdir(parents=True)
        audio.write_text(
            "#!/usr/bin/env bash\n"
            "[[ \"${1:-}\" == status-json ]] || exit 2\n"
            f"printf '%s\\n' {json.dumps(json.dumps({'scriptAvailable': True, 'runningKernel': 'test-kernel', 'state': amdgpu_state, 'overrideInstalled': amdgpu_state != 'not-installed', 'overrideSelected': amdgpu_state in ('reboot-required', 'ready'), 'activeReady': amdgpu_state == 'ready', 'rebootRequired': amdgpu_state == 'reboot-required'}, separators=(',', ':')))}\n",
            encoding="utf-8",
        )
        mesh = root / "bc250-mesh-shader.sh"
        mesh.write_text(
            "#!/usr/bin/env bash\n"
            "[[ \"${1:-}\" == status-json ]] || exit 2\n"
            "printf '%s\\n' '{\"runtimeState\":\"not-installed\",\"kernelReady\":false,\"schedulerConfigured\":false,\"schedulerActive\":false,\"globalEnabled\":false,\"nativeMeshState\":\"not-installed\",\"nativeMeshRunnerPath\":\"/tmp/bc250-r2\"}'\n",
            encoding="utf-8",
        )
        proton = root / "bc250-proton.sh"
        proton.write_text(
            "#!/usr/bin/env bash\n"
            "printf '%s\\n' '[bc250-proton] state: installed' '[bc250-proton] version: 11.6-166'\n",
            encoding="utf-8",
        )
        fan = root / "nct6687d/steamdeck-setup.sh"
        fan.parent.mkdir(parents=True, exist_ok=True)
        fan.write_text(
            "#!/usr/bin/env bash\nprintf '%s\\n' '[nct6687] state: not-installed'\nexit 1\n",
            encoding="utf-8",
        )
        video_codec = root / "video-codec/bc250-video-codec.sh"
        video_codec.parent.mkdir(parents=True, exist_ok=True)
        video_codec.write_text(
            "#!/usr/bin/env bash\n"
            "printf '%s\\n' 'state: not-installed' 'release: v0.5.1' 'session: stock'\n"
            "exit 1\n",
            encoding="utf-8",
        )
        cu_status = root / "bc250-cu-status.sh"
        cu_status.write_text(
            "#!/usr/bin/env bash\n"
            "[[ ${BC250_TEST_ELEVATED:-0} == 1 ]] || exit 2\n"
            "printf '%s\\n' '38/40'\n",
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["PATH"] = f"{bindir}:{env['PATH']}"
        return toolkit, env

    def test_without_terminal_prints_help(self):
        result = subprocess.run(
            ["bash", str(TOOLKIT)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Usage:", result.stderr)

    def test_status_accepts_missing_amdgpu_but_rejects_incomplete_integration(self):
        cases = (("not-installed", 0, False), ("invalid", 1, True))
        for state, expected, incomplete in cases:
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                toolkit, env = self.make_status_environment(Path(directory), state)
                result = subprocess.run(
                    ["bash", str(toolkit), "status"],
                    capture_output=True,
                    text=True,
                    env=env,
                )
                self.assertEqual(result.returncode, expected)
                self.assertIn("BC-250 system health", result.stdout)
                self.assertIn("24576 MiB active", result.stdout)
                self.assertIn("16 GiB configured", result.stdout)
                self.assertIn("active 150; saved 150", result.stdout)
                self.assertIn("BC-250 Sleep", result.stdout)
                for heading in (
                    "CORE SYSTEM",
                    "POWER & THERMALS",
                    "GRAPHICS STACK",
                    "HARDWARE UNLOCKS",
                    "DEVICES & CONNECTIVITY",
                ):
                    self.assertIn(heading, result.stdout)
                self.assertIn("1000-1850 MHz saved range", result.stdout)
                self.assertNotIn("config=1500", result.stdout)
                self.assertIn("3800 MHz @ 1150 mV; 90 C limit", result.stdout)
                self.assertIn("CPU core unlock", result.stdout)
                self.assertIn("6 cores / 12 threads; no automatic replay", result.stdout)
                self.assertNotIn("6 cores / 12 threads (locked)", result.stdout)
                self.assertIn("GPU compute-unit unlock", result.stdout)
                self.assertIn("BC-250 GE-Proton", result.stdout)
                self.assertIn("version 11.6-166", result.stdout)
                self.assertIn("[38/40]", result.stdout)
                self.assertIn("+14 CUs over factory route", result.stdout)
                self.assertNotIn("all compute units routed", result.stdout)
                self.assertIn("CEC setup & automation", result.stdout)
                self.assertIn("[configured]", result.stdout)
                self.assertIn("Poweroff standby", result.stdout)
                self.assertIn("Boot wake", result.stdout)
                self.assertIn("Boot wake mode", result.stdout)
                self.assertIn("\x1b[32m[polite]", result.stdout)
                self.assertLess(
                    result.stdout.index("CEC setup & automation"),
                    result.stdout.index("Poweroff standby"),
                )
                self.assertLess(
                    result.stdout.index("Poweroff standby"),
                    result.stdout.index("Boot wake"),
                )
                self.assertLess(
                    result.stdout.index("Boot wake"),
                    result.stdout.index("Boot wake mode"),
                )
                self.assertIn("CEC BUS MAP", result.stdout)
                self.assertIn("Living Room TV", result.stdout)
                self.assertIn("BC-250", result.stdout)
                expected_badge = "[invalid]" if incomplete else "[not installed]"
                self.assertIn(expected_badge, result.stdout)
                self.assertEqual("OVERALL  [attention required]" in result.stdout, incomplete)
                if incomplete:
                    self.assertIn("AMDGPU kernel fixes", result.stdout)
                else:
                    self.assertIn("OVERALL  [healthy]", result.stdout)

                plain = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
                rows = [
                    line
                    for line in plain.splitlines()
                    if re.match(r"^  .{30} \[", line)
                ]
                self.assertGreaterEqual(len(rows), 10)
                for row in rows:
                    match = re.match(r"^  .{30} \[([^]]+)\]\s+(.*)$", row)
                    self.assertIsNotNone(match, row)
                    self.assertNotEqual(
                        match.group(1).strip().casefold(),
                        match.group(2).strip().casefold(),
                        row,
                    )

    def test_status_reports_unlocked_cpu_topology_and_efi_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolkit, env = self.make_status_environment(root, "not-installed")
            power = root / "bc250-power.sh"
            content = power.read_text(encoding="utf-8")
            content = content.replace(
                "automatic unlock: disabled", "automatic unlock: EFI pre-boot method"
            ).replace(
                "6 cores / 12 threads (locked)",
                "8 cores / 16 threads (unlocked)",
            )
            power.write_text(content, encoding="utf-8")

            result = subprocess.run(
                ["bash", str(toolkit), "status"],
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("CPU core unlock", result.stdout)
            self.assertIn("[unlocked]", result.stdout)
            self.assertIn("8 cores / 16 threads; EFI pre-boot method", result.stdout)
            self.assertNotIn("8 cores / 16 threads (unlocked)", result.stdout)
            self.assertIn("EFI pre-boot method", result.stdout)

    def test_status_reports_sleep_readiness_and_selected_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, env = self.make_status_environment(Path(directory), "not-installed")
            env["SLEEP_HEALTH_OUTPUT"] = (
                "the Sleep button: s3\npower-off: wake\n"
                "S3 sleep: ready, the session goes through it\nstate: ready"
            )
            env["SLEEP_HEALTH_RC"] = "0"
            result = subprocess.run(
                ["bash", str(toolkit), "status"], env=env,
                text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertRegex(result.stdout, r"BC-250 Sleep.*\[s3\].*power-off wake")
            env["SLEEP_HEALTH_OUTPUT"] = (
                "the Sleep button: hibernate\nhibernation: off: no disk swap\nstate: attention"
            )
            env["SLEEP_HEALTH_RC"] = "2"
            result = subprocess.run(
                ["bash", str(toolkit), "status"], env=env,
                text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertRegex(result.stdout, r"BC-250 Sleep.*\[attention\].*no disk swap")

    def test_status_reports_wifi_backend_and_detects_broken_locks(self):
        cases = (
            ("iwd", None, None, None, None, "iwd", 0, "unlocked", "Steam can change the backend"),
            ("wpa_supplicant", None, None, None, None, "none", 0, "unlocked", "active services none"),
            ("iwd", "iwd", "yes", "iwd", "installed", "iwd", 0, "locked", "startup bound; update protected"),
            ("wpa_supplicant", "wpa_supplicant", "yes", "wpa_supplicant", "installed", "wpa_supplicant", 0, "locked", "startup bound; update protected"),
            ("iwd", "iwd", "yes", "iwd", "installed", "none", 0, "locked", "active services none"),
            ("wpa_supplicant", "iwd", "NO — conflicting NetworkManager configuration", "iwd", "installed", "wpa_supplicant", 1, "attention", "lock ineffective"),
            ("iwd", "iwd", "yes", "missing; rerun lock to repair", "installed", "iwd", 1, "attention", "startup binding missing or mismatched"),
            ("iwd", "iwd", "yes", "wpa_supplicant", "installed", "iwd", 1, "attention", "startup binding missing or mismatched"),
            ("iwd", "iwd", "yes", "iwd", "missing", "iwd", 1, "attention", "update protection missing"),
            ("iwd", "iwd", "yes", "iwd", "installed", "wpa_supplicant", 1, "attention", "runtime backend differs"),
            ("wpa_supplicant", None, None, None, None, "iwd", 1, "restart needed", "active services iwd"),
        )
        for backend, lock, effective, binding, protection, services, expected_rc, badge, detail in cases:
            with self.subTest(backend=backend, lock=lock, detail=detail), tempfile.TemporaryDirectory() as directory:
                toolkit, env = self.make_status_environment(Path(directory), "not-installed")
                lines = [
                    f"[bc250-wifi] Effective backend: {backend}",
                    f"[bc250-wifi] Backend lock: {lock or 'unlocked (Steam may change the backend)'}",
                    f"[bc250-wifi] Active Wi-Fi services: {services}",
                ]
                if lock:
                    lines.extend([
                        f"[bc250-wifi] Lock effective: {effective}",
                        f"[bc250-wifi] Backend startup binding: {binding}",
                        f"[bc250-wifi] SteamOS update protection: {protection}",
                    ])
                env["WIFI_HEALTH_OUTPUT"] = "\n".join(lines)
                result = subprocess.run(
                    ["bash", str(toolkit), "status"],
                    capture_output=True, text=True, env=env,
                )
                self.assertEqual(result.returncode, expected_rc, result.stdout + result.stderr)
                plain = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
                row = next(line for line in plain.splitlines() if line.strip().startswith("Wi-Fi backend"))
                self.assertIn(f"[{badge}]", row)
                self.assertIn(backend, row)
                self.assertIn(detail, row)
                self.assertLess(plain.index("DEVICES & CONNECTIVITY"), plain.index(row))
                self.assertEqual("OVERALL  [attention required]" in plain, expected_rc != 0)
                if expected_rc:
                    if lock:
                        self.assertIn("run wifi-backend lock iwd", row)
                    else:
                        self.assertIn("run wifi-backend status", row)
                    self.assertIn("Wi-Fi backend", plain.split("OVERALL", 1)[1])

    def test_status_reports_wifi_probe_failure_or_missing_data(self):
        for output, probe_rc in (("[bc250-wifi] Unrecognized Wi-Fi lock configuration", 1), ("", 0)):
            with self.subTest(output=output), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                toolkit, env = self.make_status_environment(root, "not-installed")
                # Whitespace gives genuinely empty status fields without selecting
                # the fixture shell's fallback for an empty environment variable.
                env["WIFI_HEALTH_OUTPUT"] = output or " "
                env["WIFI_HEALTH_RC"] = str(probe_rc)
                result = subprocess.run(
                    ["bash", str(toolkit), "status"],
                    capture_output=True, text=True, env=env,
                )
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                plain = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
                row = next(line for line in plain.splitlines() if line.strip().startswith("Wi-Fi backend"))
                self.assertIn("[unavailable]", row)
                self.assertIn("run wifi-backend status", row)
                self.assertIn("Wi-Fi backend", plain.split("OVERALL", 1)[1])

    def test_cpu_overclock_status_explains_boot_apply_failure(self):
        cases = (
            ("failed", 1, "[apply failed]", "journalctl -u bc250-smu-oc.service -b"),
            ("active", 0, "[enabled]", "3800 MHz @ 1150 mV; 90 C limit"),
        )
        for active, expected_rc, badge, detail in cases:
            with self.subTest(active=active), tempfile.TemporaryDirectory() as directory:
                toolkit, env = self.make_status_environment(
                    Path(directory), "not-installed"
                )
                env["CPU_OC_ENABLED"] = "enabled"
                env["CPU_OC_ACTIVE"] = active
                result = subprocess.run(
                    ["bash", str(toolkit), "status"],
                    capture_output=True,
                    text=True,
                    env=env,
                )
                self.assertEqual(result.returncode, expected_rc)
                self.assertIn("CPU overclock", result.stdout)
                self.assertIn(badge, result.stdout)
                self.assertIn(detail, result.stdout)
                self.assertNotIn("boot profile applied successfully", result.stdout)

    def test_update_badge_formats_latest_version(self):
        result = subprocess.run(
            [
                "bash",
                "-c",
                'script=$1; set -- help; source "$script" >/dev/null; '
                "TOOLKIT_UPDATE_AVAILABLE=1; TOOLKIT_LATEST_VERSION=v9.8.7; "
                "menu_graph_badge action__toolkit_update install",
                "_",
                str(TOOLKIT),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        plain = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
        self.assertEqual(plain, "[update to v9.8.7]")
        self.assertNotIn("%s", plain)

    def test_update_displays_patch_notes_before_confirmation(self):
        for notes_rc, answer in ((0, "n"), (0, "y"), (1, "n"), (1, "y")):
            with self.subTest(notes_rc=notes_rc, answer=answer):
                result = subprocess.run(
                    [
                        "bash", "-c",
                        'script=$1; notes_rc=$2; set -- help; source "$script" >/dev/null; '
                        'require_terminal() { :; }; require_normal_user() { :; }; '
                        'check_toolkit_update() { TOOLKIT_UPDATE_AVAILABLE=1; '
                        'TOOLKIT_LATEST_VERSION=v9.8.7; }; '
                        'python3() { '
                        '[[ "$3" == notes && "$4" == --expected-version && "$5" == v9.8.7 ]] '
                        '|| return 99; '
                        '[[ "$6" == --current-version && "$7" == "$TOOLKIT_VERSION" ]] '
                        '|| return 99; '
                        'if [[ $notes_rc -ne 0 ]]; then return "$notes_rc"; fi; '
                        'printf "%s\\n" "- Test patch notes"; }; '
                        'perform_toolkit_update() { echo INSTALL_CALLED; }; '
                        'cmd_toolkit_update',
                        "_", str(TOOLKIT), str(notes_rc),
                    ],
                    input=answer + "\n", capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                prompt = result.stdout.index("Download the verified artifact")
                if notes_rc == 0:
                    self.assertLess(result.stdout.index("- Test patch notes"), prompt)
                    self.assertNotIn("Could not load patch notes", result.stdout)
                else:
                    self.assertLess(result.stdout.index("Could not load patch notes"), prompt)
                    self.assertLess(result.stdout.index("/releases/tag/v9.8.7"), prompt)
                if answer == "y":
                    self.assertLess(prompt, result.stdout.index("INSTALL_CALLED"))
                else:
                    self.assertIn("Cancelled.", result.stdout)
                    self.assertNotIn("INSTALL_CALLED", result.stdout)

    def test_up_to_date_does_not_fetch_notes_or_prompt(self):
        result = subprocess.run(
            [
                "bash", "-c",
                'script=$1; set -- help; source "$script" >/dev/null; '
                'require_terminal() { :; }; require_normal_user() { :; }; '
                'check_toolkit_update() { TOOLKIT_UPDATE_AVAILABLE=0; }; '
                'python3() { echo UNEXPECTED_NOTES; return 99; }; '
                'cmd_toolkit_update',
                "_", str(TOOLKIT),
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("is up to date", result.stdout)
        self.assertNotIn("UNEXPECTED_NOTES", result.stdout)
        self.assertNotIn("Download the verified artifact", result.stdout)

    def test_update_restart_reanchors_deleted_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installation = root / "bc250-steamos"
            installation.mkdir()
            toolkit = installation / "bc250-toolkit.sh"
            shutil.copy2(TOOLKIT, toolkit)
            helper = root / "fake-update.py"
            helper.write_text(
                "import json, pathlib, shutil, sys\n"
                "args = sys.argv\n"
                "target = pathlib.Path(args[args.index('--toolkit-dir') + 1])\n"
                "version = args[args.index('--expected-version') + 1]\n"
                "backup = target.with_name(target.name + '.old')\n"
                "target.rename(backup)\n"
                "target.mkdir()\n"
                "launcher = target / 'bc250-toolkit.sh'\n"
                "launcher.write_text('#!/usr/bin/env bash\\n/bin/pwd\\necho \"arg=${1:-}\"\\n')\n"
                "launcher.chmod(0o755)\n"
                "shutil.rmtree(backup)\n"
                "print(json.dumps({'installedVersion': version}, separators=(',', ':')))\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    'script=$1; helper=$2; set -- help; source "$script" >/dev/null; '
                    "TOOLKIT_UPDATE_HELPER=$helper; TOOLKIT_UPDATE_AVAILABLE=1; "
                    "TOOLKIT_LATEST_VERSION=v9.8.7; perform_toolkit_update",
                    "_",
                    str(toolkit),
                    str(helper),
                ],
                cwd=installation,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(str(installation), result.stdout)
            self.assertIn("arg=menu", result.stdout)
            self.assertNotIn("getcwd", result.stderr)

    def test_interactive_status_reports_health_instead_of_action_failure(self):
        source = TOOLKIT.read_text(encoding="utf-8")
        status = source[source.index("show_status() {") : source.index("menu_select() {")]
        runner = source[
            source.index("run_menu_action() {") : source.index("cmd_drivers_menu() {")
        ]

        self.assertIn("sudo -v", status)
        self.assertIn(
            'status_script_capture cu_output cu_rc root "$CU_STATUS_SH" -q', status
        )
        self.assertIn(
            'status_script_capture cpu_output cpu_rc root "$POWER_SH" cpu-unlock status',
            status,
        )
        self.assertIn('"SteamOS default" good "runtime zram"', status)
        self.assertIn('"upgrade needed" warn "legacy zswap profile"', status)
        self.assertIn("system status is incomplete", runner)
        self.assertIn("if [[ ${1:-} == status ]]", runner)

    def test_component_dispatch_opens_menu_and_rejects_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolkit = root / TOOLKIT.name
            power = root / "bc250-power.sh"
            bindir = root / "bin"
            bindir.mkdir()
            shutil.copy2(TOOLKIT, toolkit)
            power.write_text(
                "#!/usr/bin/env bash\nprintf '%s\\n' \"$*\"\n",
                encoding="utf-8",
            )
            sudo = bindir / "sudo"
            sudo.write_text("#!/usr/bin/env bash\nexec \"$@\"\n", encoding="utf-8")
            sudo.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{bindir}:{env['PATH']}"

            default = subprocess.run(
                ["bash", str(toolkit), "power"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            foundation = subprocess.run(
                ["bash", str(toolkit), "power", "foundation"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            rejected = subprocess.run(
                ["bash", str(toolkit), "power", "freq", "status"],
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertEqual(default.stdout.strip(), "menu")
            self.assertEqual(foundation.stdout.strip(), "menu foundation")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Usage:", rejected.stderr)

    def test_new_component_names_and_compatibility_aliases_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolkit, call_log, env = self.make_action_environment(root)
            mappings = {
                "radv": ("bc250-mesh-shader.sh", "menu"),
                "mesh": ("bc250-mesh-shader.sh", "menu"),
                "power": ("sudo", "bash", str(root / "bc250-power.sh"), "menu"),
                "compute": ("sudo", "bash", str(root / "bc250-40cu.sh"), "menu"),
                "cpu-unlock": (
                    "sudo",
                    "bash",
                    str(root / "bc250-power.sh"),
                    "cpu-unlock",
                    "menu",
                ),
                "swap": ("sudo", "bash", str(root / "bc250-swap.sh"), "menu"),
            }
            for command, expected in mappings.items():
                with self.subTest(command=command):
                    call_log.unlink(missing_ok=True)
                    subprocess.run(
                        ["bash", str(toolkit), command],
                        check=True,
                        capture_output=True,
                        text=True,
                        env=env,
                    )
                    self.assertEqual(
                        call_log.read_text(encoding="utf-8").strip(),
                        "|".join(expected) + "|machine=",
                    )

    def test_helixsr_commands_delegate_arguments_without_sudo(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolkit, call_log, env = self.make_action_environment(root)
            dlss = root / "local dlss.dll"
            target = root / "amd_fidelityfx_upscaler_dx12.dll"
            cases = (
                (("helixsr-prepare",), ("bc250-helixsr.sh", "prepare")),
                (
                    ("helixsr-prepare", str(dlss)),
                    ("bc250-helixsr.sh", "prepare", str(dlss)),
                ),
                (
                    ("helixsr-prepare", "--latest"),
                    ("bc250-helixsr.sh", "prepare", "--latest"),
                ),
                (
                    ("helixsr-prepare", "--latest", str(dlss)),
                    ("bc250-helixsr.sh", "prepare", "--latest", str(dlss)),
                ),
                (
                    ("helixsr-payload-status",),
                    ("bc250-helixsr.sh", "payload-status"),
                ),
                (
                    ("helixsr-install", str(target)),
                    ("bc250-helixsr.sh", "install", str(target)),
                ),
                (
                    ("helixsr-uninstall", str(target)),
                    ("bc250-helixsr.sh", "uninstall", str(target)),
                ),
                (
                    ("helixsr-uninstall", "--all"),
                    ("bc250-helixsr.sh", "uninstall", "--all"),
                ),
            )
            for arguments, expected in cases:
                with self.subTest(arguments=arguments):
                    call_log.unlink(missing_ok=True)
                    subprocess.run(
                        ["bash", str(toolkit), *arguments],
                        check=True,
                        capture_output=True,
                        text=True,
                        env=env,
                    )
                    self.assertEqual(
                        call_log.read_text(encoding="utf-8").strip(),
                        "|".join(expected) + "|machine=",
                    )

    def test_helixsr_commands_reject_wrong_argument_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, call_log, env = self.make_action_environment(Path(directory))
            for arguments in (
                ("helixsr-prepare", "--latest", "one", "two"),
                ("helixsr-payload-status", "unexpected"),
                ("helixsr-install",),
                ("helixsr-install", "one", "two"),
                ("helixsr-uninstall",),
            ):
                with self.subTest(arguments=arguments):
                    result = subprocess.run(
                        ["bash", str(toolkit), *arguments],
                        capture_output=True,
                        text=True,
                        env=env,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(call_log.exists())

    def test_action_dispatch_is_a_fixed_allowlist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolkit, call_log, env = self.make_action_environment(root)
            mappings = {
                "storage-install": ("sudo", "bc250-storage.sh", "install"),
                "storage-repair": ("sudo", "bc250-storage.sh", "repair-infrastructure"),
                "power-install": ("sudo", "bc250-power.sh", "all"),
                "ram-install": ("sudo", "bc250-ram-split.sh", "install"),
                "swap-zram-install": ("sudo", "bc250-swap.sh", "install", "zram"),
                "swap-zswap-install": ("sudo", "bc250-swap.sh", "install", "zswap"),
                "compute-build": ("sudo", "bc250-40cu.sh", "prep"),
                "ac3-install": ("direct", "hdmi-ac3/hdmi-ac3.sh", "install"),
                "proton-install": ("direct", "bc250-proton.sh", "install"),
                "proton-update": ("direct", "bc250-proton.sh", "update"),
                "cec-setup": ("direct", "bc250-cec.sh", "setup"),
                "cec-repair": ("direct", "bc250-cec.sh", "repair"),
                "persistence-install": (
                    "sudo",
                    "bc250-update-persistence.sh",
                    "install",
                    "all",
                ),
                "aic-install": ("sudo", "aic8800/steamdeck-setup.sh", "install"),
                "fan-install": ("sudo", "nct6687d/steamdeck-setup.sh", "install"),
                "video-codec-install": (
                    "sudo",
                    "video-codec/bc250-video-codec.sh",
                    "install",
                    "--without-32bit",
                ),
                "audio-build": ("direct", "bc250-audio-fix/patch-driver.sh"),
                "mesh-setup": ("direct", "bc250-mesh-shader.sh", "setup"),
                "directmesh-install": ("direct", "bc250-mesh-shader.sh", "setup", "--directmesh"),
                "native-mesh-remove": ("direct", "bc250-mesh-shader.sh", "uninstall", "--native-mesh"),
                "decky-install": ("direct", "decky-plugin/install.sh", "install"),
                "desktop-install": ("direct", "desktop-control/install.sh", "install"),
                "coolercontrol-install": ("direct", "coolercontrol/install.sh", "install"),
                "persistence-remove": (
                    "sudo",
                    "bc250-update-persistence.sh",
                    "remove",
                    "all",
                ),
            }
            for component in (
                "storage",
                "power",
                "ram",
                "swap",
                "compute",
                "cec",
                "ac3",
                "proton",
                "aic",
                "fan",
                "audio",
                "mesh",
                "video-codec",
                "decky",
                "desktop",
                "coolercontrol",
            ):
                mappings[f"{component}-remove"] = (
                    "direct",
                    "bc250-maintenance.sh",
                    "uninstall",
                    component,
                    "--yes",
                )

            for operation, (mode, relative, *arguments) in mappings.items():
                with self.subTest(operation=operation):
                    call_log.unlink(missing_ok=True)
                    subprocess.run(
                        ["bash", str(toolkit), "action", operation],
                        check=True,
                        capture_output=True,
                        text=True,
                        env=env,
                    )
                    if mode == "sudo":
                        expected = ["sudo", "bash", str(root / relative), *arguments]
                    else:
                        expected = [relative, *arguments]
                    self.assertEqual(
                        call_log.read_text(encoding="utf-8").strip(),
                        "|".join(expected) + "|machine=1",
                    )

    def test_action_rejects_unknown_ids_and_wrong_argument_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, call_log, env = self.make_action_environment(Path(directory))
            for arguments in (
                ("action",),
                ("action", "power-install", "unexpected"),
                ("action", "bc250-power.sh"),
            ):
                with self.subTest(arguments=arguments):
                    result = subprocess.run(
                        ["bash", str(toolkit), *arguments],
                        capture_output=True,
                        text=True,
                        env=env,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(call_log.exists())

    def make_auto_base_installation_environment(
        self, root, audio_state="not-installed", radv_state="not-installed"
    ):
        toolkit = root / TOOLKIT.name
        shutil.copy2(TOOLKIT, toolkit)
        bindir = root / "bin"
        bindir.mkdir()
        call_log = root / "calls"
        audio_state_file = root / "audio-state"
        radv_state_file = root / "radv-state"
        ram_state_file = root / "ram-state"
        power_state_file = root / "power-state"
        audio_state_file.write_text(audio_state, encoding="ascii")
        radv_state_file.write_text(radv_state, encoding="ascii")

        sudo = bindir / "sudo"
        sudo.write_text("#!/usr/bin/env bash\nexec \"$@\"\n", encoding="utf-8")
        sudo.chmod(0o755)

        power = root / "bc250-power.sh"
        power.write_text(
            "#!/usr/bin/env bash\n"
            "case \"${1:-}\" in\n"
            "  foundation-ready) [[ -e \"$POWER_STATE_FILE\" ]] ;;\n"
            "  all) printf 'power|all\\n' >> \"$CALL_LOG\"; touch \"$POWER_STATE_FILE\" ;;\n"
            "  *) exit 2 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        ram = root / "bc250-ram-split.sh"
        ram.write_text(
            "#!/usr/bin/env bash\n"
            "case \"${1:-}\" in\n"
            "  status-json) if [[ -e \"$RAM_STATE_FILE\" ]]; then state=$(< \"$RAM_STATE_FILE\"); else state=not-installed; fi; printf '{\"toolState\":\"%s\"}\\n' \"$state\" ;;\n"
            "  install) printf 'ram|install\\n' >> \"$CALL_LOG\"; printf 'verified\\n' > \"$RAM_STATE_FILE\" ;;\n"
            "  *) exit 2 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        audio = root / "bc250-audio-fix/patch-driver.sh"
        audio.parent.mkdir(parents=True)
        audio.write_text(
            "#!/usr/bin/env bash\n"
            "if [[ \"${1:-}\" == status-json ]]; then\n"
            "  state=$(< \"$AUDIO_STATE_FILE\")\n"
            "  [[ $state == ready ]] && active=true || active=false\n"
            "  [[ $state == reboot-required ]] && reboot=true || reboot=false\n"
            "  printf '{\"state\":\"%s\",\"activeReady\":%s,\"rebootRequired\":%s}\\n' \"$state\" \"$active\" \"$reboot\"\n"
            "else\n"
            "  printf 'audio|install\\n' >> \"$CALL_LOG\"\n"
            "  printf 'reboot-required\\n' > \"$AUDIO_STATE_FILE\"\n"
            "fi\n",
            encoding="utf-8",
        )
        mesh = root / "bc250-mesh-shader.sh"
        mesh.write_text(
            "#!/usr/bin/env bash\n"
            "if [[ \"${1:-}\" == status-json ]]; then\n"
            "  state=$(< \"$RADV_STATE_FILE\")\n"
            "  case $state in\n"
            "    active) printf '%s\\n' '{\"runtimeState\":\"ready\",\"kernelReady\":true,\"schedulerConfigured\":true,\"schedulerActive\":true,\"globalEnabled\":true}' ;;\n"
            "    reboot-required) printf '%s\\n' '{\"runtimeState\":\"ready\",\"kernelReady\":true,\"schedulerConfigured\":true,\"schedulerActive\":false,\"globalEnabled\":false}' ;;\n"
            "    *) printf '%s\\n' '{\"runtimeState\":\"not-installed\",\"kernelReady\":false,\"schedulerConfigured\":false,\"schedulerActive\":false,\"globalEnabled\":false}' ;;\n"
            "  esac\n"
            "elif [[ \"${1:-}\" == setup ]]; then\n"
            "  printf 'mesh|%s\\n' \"$*\" >> \"$CALL_LOG\"\n"
            "  printf 'reboot-required\\n' > \"$RADV_STATE_FILE\"\n"
            "else exit 2\n"
            "fi\n",
            encoding="utf-8",
        )

        (root / "bc250-maintenance.sh").write_text(
            '#!/bin/bash\n[[ "$1" == track ]] || exit 2\n'
            'power=missing; [[ ! -e "$POWER_STATE_FILE" ]] || power=installed\n'
            'ram=missing; [[ ! -e "$RAM_STATE_FILE" ]] || ram=$(cat "$RAM_STATE_FILE")\n'
            'printf "power=%s ram=%s audio=%s mesh=%s\\n" "$power" "$ram" '
            '"$(cat "$AUDIO_STATE_FILE")" "$(cat "$RADV_STATE_FILE")" >> "$FEATURE_SNAPSHOTS"\n'
        )

        env = {
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "CALL_LOG": str(call_log),
            "AUDIO_STATE_FILE": str(audio_state_file),
            "RADV_STATE_FILE": str(radv_state_file),
            "RAM_STATE_FILE": str(ram_state_file),
            "POWER_STATE_FILE": str(power_state_file),
            "FEATURE_SNAPSHOTS": str(root / "feature-snapshots"),
        }
        return toolkit, call_log, ram_state_file, env

    def test_auto_base_installation_installs_foundation_then_pauses_for_amdgpu_reboot(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, call_log, _, env = self.make_auto_base_installation_environment(
                Path(directory)
            )
            result = subprocess.run(
                ["bash", str(toolkit), "action", "auto-base-installation"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                ["power|all", "ram|install", "audio|install"],
            )
            self.assertIn("Reboot to activate the AMDGPU kernel fixes", result.stdout)
            self.assertNotIn("mesh|setup", call_log.read_text(encoding="utf-8"))
            snapshots = Path(env["FEATURE_SNAPSHOTS"]).read_text().splitlines()
            self.assertIn("power=installed ram=missing audio=not-installed mesh=not-installed", snapshots)
            self.assertIn("power=installed ram=verified audio=not-installed mesh=not-installed", snapshots)
            self.assertIn("power=installed ram=verified audio=reboot-required mesh=not-installed", snapshots)
            self.assertIn("no separate tracking command is needed", result.stdout)

    def test_auto_base_installation_resumes_with_radv_after_amdgpu_reboot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolkit, call_log, ram_state_file, env = self.make_auto_base_installation_environment(
                root, audio_state="ready"
            )
            Path(env["POWER_STATE_FILE"]).touch()
            ram_state_file.write_text("verified\n", encoding="ascii")

            result = subprocess.run(
                ["bash", str(toolkit), "action", "auto-base-installation"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(call_log.read_text(encoding="utf-8").strip(), "mesh|setup")
            self.assertIn("Reboot to activate the scheduler policy", result.stdout)
            self.assertIn("power=installed ram=verified audio=ready mesh=reboot-required",
                          Path(env["FEATURE_SNAPSHOTS"]).read_text())

    def test_graphics_setup_rebuilds_valid_retained_amdgpu_state(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, call_log, _, env = self.make_auto_base_installation_environment(
                Path(directory), audio_state="rebuild-required"
            )

            result = subprocess.run(
                ["bash", str(toolkit), "action", "graphics-setup"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertEqual(call_log.read_text(encoding="utf-8").strip(), "audio|install")
            self.assertIn("Rebuilding the AMDGPU prerequisite", result.stdout)
            self.assertIn("Reboot to activate the AMDGPU kernel fixes", result.stdout)

    def test_graphics_setup_forwards_unmanaged_runtime_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            toolkit, call_log, _, env = self.make_auto_base_installation_environment(
                root, audio_state="ready"
            )
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    'script=$1; set -- help; source "$script" >/dev/null; '
                    "run_graphics_setup --replace-unmanaged",
                    "_",
                    str(toolkit),
                ],
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                call_log.read_text(encoding="utf-8").strip(),
                "mesh|setup --replace-unmanaged",
            )

    def test_auto_base_installation_rejects_invalid_state_before_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, call_log, ram_state_file, env = self.make_auto_base_installation_environment(
                Path(directory)
            )
            ram_state_file.write_text("invalid\n", encoding="ascii")
            result = subprocess.run(
                ["bash", str(toolkit), "action", "auto-base-installation"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("RAM / VRAM helper is incomplete", result.stderr)
            self.assertFalse(call_log.exists())

    def test_inventory_json_uses_maintenance_states_without_terminal_output(self):
        with tempfile.TemporaryDirectory() as directory:
            toolkit, env = self.make_inventory_environment(Path(directory))
            result = subprocess.run(
                ["bash", str(toolkit), "inventory-json"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            inventory = json.loads(result.stdout)
            self.assertEqual(inventory["schemaVersion"], 1)
            self.assertEqual(
                [component["id"] for component in inventory["components"]],
                [
                    "trainer",
                    "desktop",
                    "decky",
                    "coolercontrol",
                    "cec",
                    "ac3",
                    "sleep",
                    "power",
                    "ram",
                    "swap",
                    "compute",
                    "proton",
                    "helixsr",
                    "native-mesh",
                    "video-codec",
                    "mesh",
                    "audio",
                    "fan",
                    "aic",
                    "storage",
                ],
            )
            states = {
                component["id"]: component["state"]
                for component in inventory["components"]
            }
            self.assertEqual(states["power"], "installed")
            self.assertEqual(states["sleep"], "installed")
            self.assertEqual(states["cec"], "partial")
            self.assertEqual(states["decky"], "not-installed")
            self.assertTrue(
                set(states.values())
                <= {"installed", "partial", "data-preserved", "not-installed"}
            )
            self.assertNotIn("\x1b", result.stdout)
            self.assertEqual(result.stderr, "")

    def test_inventory_json_rejects_extra_arguments(self):
        result = subprocess.run(
            ["bash", str(TOOLKIT), "inventory-json", "unexpected"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Usage:", result.stderr)

    def test_video_codec_confirmation_controls_32bit_companion(self):
        command = (
            'script=$1; answer=$2; set -- help; source "$script" >/dev/null; '
            'sudo() { printf "COMMAND:%s\\n" "$*"; }; '
            'printf "%s\\n" "$answer" | install_video_codec_selected'
        )
        for answer, expected in (
            ("y", "install --with-32bit"),
            ("n", "install --without-32bit"),
            ("", "install --without-32bit"),
        ):
            with self.subTest(answer=answer):
                result = subprocess.run(
                    ["bash", "-c", command, "_", str(TOOLKIT), answer],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                self.assertIn(expected, result.stdout)

    def test_script_parses(self):
        subprocess.run(
            ["bash", "-n", str(TOOLKIT), str(ROOT / "bc250-maintenance.sh")],
            check=True,
        )


if __name__ == "__main__":
    unittest.main()
