import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AIC_INSTALLER = ROOT / "aic8800/steamdeck-setup.sh"
AIC_HELPER = ROOT / "aic8800/aic8800-ensure-modules.sh"
AIC_SERVICE = ROOT / "aic8800/aic8800-modules.service"
AIC_DRIVER = ROOT / "aic8800/src/USB/driver_fw/drivers/aic8800"
FAN_INSTALLER = ROOT / "nct6687d/steamdeck-setup.sh"
FAN_FETCHER = ROOT / "nct6687d/fetch-source.sh"
FAN_HELPER = ROOT / "nct6687d/nct6687-ensure-module.sh"
FAN_SERVICE = ROOT / "nct6687d/nct6687-modules.service"
AUDIO_INSTALLER = ROOT / "bc250-audio-fix/patch-driver.sh"
AUDIO_ROLLBACK = ROOT / "bc250-audio-fix/rollback.sh"
AUDIO_BOOT_CONFIG = ROOT / "bc250-audio-fix/boot-config.sh"
AUDIO_CLEAN = ROOT / "bc250-audio-fix/clean.sh"
AUDIO_PREREQS = ROOT / "bc250-audio-fix/ensure-build-prereqs.sh"
AUDIO_MKINITCPIO = ROOT / "bc250-audio-fix/mkinitcpio-compat.sh"
HDMI_AC3 = ROOT / "hdmi-ac3/hdmi-ac3.sh"
METRICS_PATCH = ROOT / "bc250-audio-fix/bc250-cyan-skillfish-gpu-telemetry.patch"
GFXCLK_PATCH = ROOT / "bc250-audio-fix/bc250-cyan-skillfish-gfxclk.patch"
METRICS_72_PATCH = (
    ROOT / "bc250-audio-fix/bc250-cyan-skillfish-gpu-telemetry-7.2.patch"
)
GFXCLK_72_PATCH = ROOT / "bc250-audio-fix/bc250-cyan-skillfish-gfxclk-7.2.patch"
SCLK_PATCH = ROOT / "bc250-audio-fix/bc250-cyan-skillfish-sclk-range.patch"
EIGHT_CORE_METRICS_PATCH = (
    ROOT / "bc250-audio-fix/bc250-cyan-skillfish-8core-metrics.patch"
)
EIGHT_CORE_METRICS_616_PATCH = (
    ROOT / "bc250-audio-fix/bc250-cyan-skillfish-8core-metrics-6.16.patch"
)
EIGHT_CORE_METRICS_618_PATCH = (
    ROOT / "bc250-audio-fix/bc250-cyan-skillfish-8core-metrics-6.18.patch"
)
TTM_PATCH = ROOT / "bc250-audio-fix/bc250-amdgpu-ttm-null-page-guard.patch"
KFD_RUNLIST_616_PATCH = (
    ROOT / "bc250-audio-fix/bc250-kfd-flush-by-runlist-6.16.patch"
)
KFD_RUNLIST_618_PATCH = (
    ROOT / "bc250-audio-fix/bc250-kfd-flush-by-runlist-6.18.patch"
)
DP_AUDIO_PATCH = ROOT / "bc250-audio-fix/0002-bc250-audio.patch"
DP_CLOCK_616_PATCH = ROOT / "bc250-audio-fix/bc250-dp-audio-clock-6.16.patch"
GFX1013_ATTESTATION_PATCH = (
    ROOT / "bc250-audio-fix/bc250-gfx1013-attestation.patch"
)
GFX1013_GFXOFF_739_PATCH = (
    ROOT / "bc250-audio-fix/bc250-gfx1013-compute-gfxoff-guard-7.3.9.patch"
)
DCN201_PCON_PATCH = ROOT / "bc250-audio-fix/bc250-dcn201-pcon-hdmi21.patch"
DCN201_DSC_PATCH = ROOT / "bc250-audio-fix/bc250-dcn201-dsc-enable.patch"


class DriverLifecycleTests(unittest.TestCase):
    def audio_status_environment(self, root):
        bindir = root / "bin"
        bindir.mkdir()
        module_dir = root / "modules"
        module = module_dir / "amdgpu.ko.zst"
        boot_config = root / "boot-config.sh"
        (bindir / "modinfo").write_text(
            '#!/bin/sh\nprintf "%s\\n" "${BC250_TEST_MODINFO_PATH:-$BC250_GFX1013_MODULE}"\n',
            encoding="utf-8",
        )
        (bindir / "modinfo").chmod(0o755)
        boot_config.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            '  present) [ "${BC250_TEST_BOOT_PRESENT:-0}" = 1 ] ;;\n'
            '  configured) [ "${BC250_TEST_BOOT_CONFIGURED:-0}" = 1 ] ;;\n'
            '  runlist-configured) [ "${BC250_TEST_BOOT_RUNLIST_CONFIGURED:-0}" = 1 ] ;;\n'
            "  *) exit 1 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        boot_config.chmod(0o755)
        return {
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "BC250_GFX1013_MODULE": str(module),
            "BC250_AUDIO_MARKER": str(module_dir / ".bc250-audio-fix"),
            "BC250_METRICS_MARKER": str(module_dir / ".bc250-metrics-fix"),
            "BC250_GFX1013_MARKER": str(module_dir / ".bc250-gfx1013-fix"),
            "BC250_GFX1013_ACTIVE": str(root / "sys" / "bc250_gfx1013_fix"),
            "BC250_AMDGPU_REVISION_ACTIVE": str(
                root / "sys" / "bc250_amdgpu_revision"
            ),
            "BC250_AMDGPU_BOOT_CONFIG": str(boot_config),
        }

    def install_audio_status_fixture(self, env):
        module = Path(env["BC250_GFX1013_MODULE"])
        module.parent.mkdir(parents=True, exist_ok=True)
        module.write_bytes(b"patched amdgpu\n")
        digest = hashlib.sha256(module.read_bytes()).hexdigest()
        for key in (
            "BC250_AUDIO_MARKER",
            "BC250_METRICS_MARKER",
            "BC250_GFX1013_MARKER",
        ):
            Path(env[key]).write_text(
                f"{digest} smu-8core-metrics-r1\n", encoding="ascii"
            )

    def audio_status_json(self, env):
        result = subprocess.run(
            ["bash", str(AUDIO_INSTALLER), "status-json"],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(len(result.stdout.splitlines()), 1)
        return json.loads(result.stdout)

    def test_audio_status_json_reports_current_kernel_lifecycle(self):
        with tempfile.TemporaryDirectory() as directory:
            env = self.audio_status_environment(Path(directory))
            status = self.audio_status_json(env)
            self.assertEqual(
                status,
                {
                    "scriptAvailable": True,
                    "runningKernel": os.uname().release,
                    "state": "not-installed",
                    "overrideInstalled": False,
                    "overrideSelected": False,
                    "activeReady": False,
                    "rebootRequired": False,
                },
            )

            self.install_audio_status_fixture(env)
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "reboot-required")
            self.assertTrue(status["overrideInstalled"])
            self.assertTrue(status["overrideSelected"])
            self.assertFalse(status["activeReady"])
            self.assertTrue(status["rebootRequired"])

            active = Path(env["BC250_GFX1013_ACTIVE"])
            active.parent.mkdir(parents=True)
            active.write_text("wrong-commit\n", encoding="ascii")
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "reboot-required")
            self.assertFalse(status["activeReady"])

            active.write_text(
                "d3e6dc062c34d2523db0abe5741d1f5b0dea00d9\n",
                encoding="ascii",
            )
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "reboot-required")
            self.assertFalse(status["activeReady"])

            revision_active = Path(env["BC250_AMDGPU_REVISION_ACTIVE"])
            revision_active.write_text(
                "smu-8core-metrics-r1\n", encoding="ascii"
            )
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "ready")
            self.assertTrue(status["activeReady"])
            self.assertFalse(status["rebootRequired"])

    def test_audio_status_json_rejects_partial_or_unselected_override(self):
        with tempfile.TemporaryDirectory() as directory:
            env = self.audio_status_environment(Path(directory))
            self.install_audio_status_fixture(env)
            Path(env["BC250_METRICS_MARKER"]).write_text("0" * 64 + "\n")
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "invalid")
            self.assertFalse(status["overrideInstalled"])
            self.assertTrue(status["overrideSelected"])

            metrics_marker = Path(env["BC250_METRICS_MARKER"])
            metrics_marker.unlink()
            metrics_marker.symlink_to(Path(env["BC250_AUDIO_MARKER"]))
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "invalid")
            self.assertFalse(status["overrideInstalled"])

            metrics_marker.unlink()
            self.install_audio_status_fixture(env)
            env["BC250_TEST_MODINFO_PATH"] = str(Path(directory) / "stock-amdgpu.ko.zst")
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "invalid")
            self.assertTrue(status["overrideInstalled"])
            self.assertFalse(status["overrideSelected"])

    def test_audio_status_json_distinguishes_rebuild_from_invalid_boot_state(self):
        with tempfile.TemporaryDirectory() as directory:
            env = self.audio_status_environment(Path(directory))
            env["BC250_TEST_BOOT_PRESENT"] = "1"
            self.assertEqual(self.audio_status_json(env)["state"], "invalid")

            env["BC250_TEST_BOOT_CONFIGURED"] = "1"
            status = self.audio_status_json(env)
            self.assertEqual(status["state"], "rebuild-required")
            self.assertFalse(status["rebootRequired"])

            env["BC250_TEST_BOOT_CONFIGURED"] = "0"
            env["BC250_TEST_BOOT_RUNLIST_CONFIGURED"] = "1"
            self.assertEqual(self.audio_status_json(env)["state"], "rebuild-required")

        help_result = subprocess.run(
            ["bash", str(AUDIO_INSTALLER), "help"],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("status-json", help_result.stdout)

    def test_status_entrypoints_are_read_only_and_do_not_require_sudo(self):
        for script, prefix in (
            (AIC_INSTALLER, "[aic8800]"),
            (FAN_INSTALLER, "[nct6687]"),
            (AUDIO_INSTALLER, "[bc250-amdgpu]"),
        ):
            result = subprocess.run(
                ["bash", str(script), "status"],
                capture_output=True,
                text=True,
            )
            self.assertIn(prefix, result.stdout)
            self.assertIn("state:", result.stdout)
            self.assertIn(result.returncode, (0, 1))

    def test_missing_amdgpu_scheduler_policy_prints_install_command(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = os.environ.copy()
            env.update(
                {
                    "SCHED_CONFIG": str(root / "bc250-amdgpu.cfg"),
                    "GRUB_DEFAULT": str(root / "grub"),
                    "GRUB_CFG": str(root / "grub.cfg"),
                    "PROC_CMDLINE": str(root / "cmdline"),
                    "AMDGPU_KEEP_FILE": str(root / "bc250-amdgpu.conf"),
                }
            )

            result = subprocess.run(
                ["bash", str(AUDIO_BOOT_CONFIG), "status"],
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertEqual(result.returncode, 1)
            self.assertIn("scheduler policy: not configured", result.stdout)
            self.assertIn(
                f"install with: sudo bash {AUDIO_BOOT_CONFIG} install",
                result.stdout,
            )

    def test_active_scheduler_policy_handles_root_only_generated_grub(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "bc250-amdgpu.cfg"
            keep = root / "bc250-amdgpu.conf"
            cmdline = root / "cmdline"
            policy = root / "sched_policy"
            protected = root / "efi"
            config.write_text(
                "# BC-250 AMDGPU scheduler policy managed by "
                "bc250-audio-fix/boot-config.sh.\n"
                "# Required by the GFX1013 async-compute queue repair.\n"
                'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT:-} '
                'amdgpu.sched_policy=2"\n',
                encoding="utf-8",
            )
            keep.write_text(
                "# Toolkit state preserved by SteamOS atomic updates.\n"
                "# Generated by bc250-update-persistence.sh.\n"
                f"{config}\n"
                "/etc/systemd/system/bc250-persistence-recovery.service\n"
                "/etc/systemd/system/local-fs.target.wants/"
                "bc250-persistence-recovery.service\n"
                "/etc/systemd/system/var-lib-bc250\\x2dcontrol.mount\n"
                "/etc/systemd/system/local-fs.target.wants/"
                "var-lib-bc250\\x2dcontrol.mount\n",
                encoding="utf-8",
            )
            cmdline.write_text("quiet amdgpu.sched_policy=2\n", encoding="utf-8")
            policy.write_text("2\n", encoding="utf-8")
            protected.mkdir(mode=0o000)
            bindir = root / "bin"
            bindir.mkdir()
            stat = bindir / "stat"
            stat.write_text(
                '#!/bin/sh\n[ "$2" = %u ] && { echo 0; exit; }; echo 644\n',
                encoding="utf-8",
            )
            stat.chmod(0o755)
            env = os.environ.copy()
            env.update(
                {
                    "SCHED_CONFIG": str(config),
                    "GRUB_DEFAULT": str(root / "default-grub"),
                    "GRUB_CFG": str(protected / "grub.cfg"),
                    "PROC_CMDLINE": str(cmdline),
                    "SCHED_POLICY_PARAM": str(policy),
                    "AMDGPU_KEEP_FILE": str(keep),
                    "PATH": f"{bindir}:{env['PATH']}",
                }
            )
            try:
                result = subprocess.run(
                    ["bash", str(AUDIO_BOOT_CONFIG), "status"],
                    check=True,
                    capture_output=True,
                    text=True,
                    env=env,
                )
            finally:
                protected.chmod(0o700)

            self.assertIn("configured and active", result.stdout)

            policy.write_text("0\n", encoding="utf-8")
            pending = subprocess.run(
                ["bash", str(AUDIO_BOOT_CONFIG), "status"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertIn("configured; reboot needed", pending.stdout)

    def test_kfd_runlist_status_requires_exclusive_generated_grub_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "bc250-amdgpu.cfg"
            grub = root / "grub.cfg"
            keep = root / "bc250-amdgpu.conf"
            runlist = root / "bc250_flush_by_runlist"
            config.write_text(
                "# BC-250 KFD HWS runlist TLB-flush workaround managed by "
                "bc250-audio-fix/boot-config.sh.\n"
                "# Opt-in workaround for stale compute translations; incompatible "
                "with amdgpu.sched_policy=2.\n"
                'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT:-} '
                'amdgpu.bc250_flush_by_runlist=1"\n',
                encoding="utf-8",
            )
            grub.write_text(
                "steamenv_boot linux /boot/vmlinuz quiet "
                "amdgpu.bc250_flush_by_runlist=1\n",
                encoding="utf-8",
            )
            keep.write_text(
                "# Toolkit state preserved by SteamOS atomic updates.\n"
                "# Generated by bc250-update-persistence.sh.\n"
                f"{config}\n"
                "/etc/systemd/system/bc250-persistence-recovery.service\n"
                "/etc/systemd/system/local-fs.target.wants/"
                "bc250-persistence-recovery.service\n"
                "/etc/systemd/system/var-lib-bc250\\x2dcontrol.mount\n"
                "/etc/systemd/system/local-fs.target.wants/"
                "var-lib-bc250\\x2dcontrol.mount\n",
                encoding="utf-8",
            )
            runlist.write_text("Y\n", encoding="utf-8")
            bindir = root / "bin"
            bindir.mkdir()
            stat = bindir / "stat"
            stat.write_text(
                '#!/bin/sh\n[ "$2" = %u ] && { echo 0; exit; }; echo 644\n',
                encoding="utf-8",
            )
            stat.chmod(0o755)
            env = os.environ.copy()
            env.update(
                {
                    "SCHED_CONFIG": str(config),
                    "GRUB_DEFAULT": str(root / "default-grub"),
                    "GRUB_CFG": str(grub),
                    "PROC_CMDLINE": str(root / "cmdline"),
                    "RUNLIST_PARAM": str(runlist),
                    "AMDGPU_KEEP_FILE": str(keep),
                    "PATH": f"{bindir}:{env['PATH']}",
                }
            )

            status = subprocess.run(
                ["bash", str(AUDIO_BOOT_CONFIG), "status"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertIn("hardware scheduling retained", status.stdout)
            self.assertIn("configured and active", status.stdout)
            self.assertEqual(
                subprocess.run(
                    ["bash", str(AUDIO_BOOT_CONFIG), "runlist-configured"],
                    env=env,
                ).returncode,
                0,
            )
            self.assertNotEqual(
                subprocess.run(
                    ["bash", str(AUDIO_BOOT_CONFIG), "configured"], env=env
                ).returncode,
                0,
            )

            grub.write_text(
                "steamenv_boot linux /boot/vmlinuz quiet "
                "amdgpu.bc250_flush_by_runlist=1 amdgpu.sched_policy=2\n",
                encoding="utf-8",
            )
            invalid = subprocess.run(
                ["bash", str(AUDIO_BOOT_CONFIG), "status"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(invalid.returncode, 0)
            self.assertIn("incomplete", invalid.stdout)

    def test_audio_uninstall_routes_noninteractive_slot_rollbacks(self):
        with tempfile.TemporaryDirectory() as directory:
            bindir = Path(directory)
            call_log = bindir / "sudo-call"
            (bindir / "id").write_text(
                "#!/bin/sh\n[ \"$1\" = -u ] && { echo 1000; exit 0; }\n"
                "exec /usr/bin/id \"$@\"\n",
                encoding="utf-8",
            )
            (bindir / "sudo").write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$@\" >> \"$SUDO_CALL_LOG\"\n",
                encoding="utf-8",
            )
            (bindir / "flock").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            os.chmod(bindir / "id", 0o755)
            os.chmod(bindir / "sudo", 0o755)
            os.chmod(bindir / "flock", 0o755)
            env = os.environ.copy()
            env["PATH"] = f"{bindir}:{env['PATH']}"
            env["SUDO_CALL_LOG"] = str(call_log)

            result = subprocess.run(
                ["bash", str(AUDIO_INSTALLER), "uninstall"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                [
                    "env",
                    "BC250_PRESERVE_AMDGPU_BOOT_CONFIG=1",
                    str(AUDIO_ROLLBACK),
                    "--all",
                    str(ROOT / "bc250-audio-fix/cleanup-other-slot.sh"),
                    "--skip-current",
                    "env",
                    "BC250_FORCE_GRUB_REGEN=1",
                    str(AUDIO_BOOT_CONFIG),
                    "remove",
                ],
            )
            self.assertIn("build output were preserved", result.stdout)

    def test_aic_uninstall_disables_repair_before_removing_artifacts(self):
        script = AIC_INSTALLER.read_text(encoding="utf-8")
        disable = script.index(
            "systemctl disable --now aic8800-modules.service"
        )
        remove_modules = script.index(
            "for path in /usr/lib/modules/*/updates/aic8800/aic_load_fw.ko"
        )
        self.assertLess(disable, remove_modules)
        self.assertIn(
            'rm -rf "$AIC_DATA_DIR/firmware" "$AIC_DATA_DIR/modules"',
            script,
        )
        self.assertNotIn('rm -rf "$ROOT_SOURCE"', script)
        self.assertIn("persistent source preserved", script)
        self.assertIn("aic_zlp_quirk aic8800_fdrv aic_load_fw", script)
        self.assertIn("aic_zlp_quirk.ko", script)

    def test_aic_new_driver_ids_and_switch_paths_are_integrated(self):
        installer = AIC_INSTALLER.read_text(encoding="utf-8")
        usb_header = (AIC_DRIVER / "aic8800_fdrv/aicwf_usb.h").read_text(
            encoding="utf-8"
        )
        usb_source = (AIC_DRIVER / "aic8800_fdrv/aicwf_usb.c").read_text(
            encoding="utf-8"
        )

        self.assertIn("USB_PRODUCT_ID_AIC8800D80_UGREEN  0x8D88", usb_header)
        self.assertIn("USB_PRODUCT_ID_AIC8800D80_UGREEN", usb_source)
        self.assertIn('ATTRS{idProduct}=="5724"', installer)
        self.assertIn('eject "$msc_block"', installer)
        self.assertIn(
            "base-devel git util-linux usb_modeswitch",
            installer,
        )
        self.assertNotIn("base-devel git eject usb_modeswitch", installer)
        self.assertIn("MODESWITCH_MESSAGE2", installer)
        self.assertIn('modprobe aic_load_fw', installer)
        first_switch = installer.index('if msc_block=$(find_aic_msc_block_device)')
        self.assertLess(installer.index('modprobe aic_load_fw'), first_switch)
        self.assertLess(installer.index('modprobe aic8800_fdrv'), first_switch)
        self.assertTrue((AIC_DRIVER / "aic_zlp_quirk/aic_zlp_quirk.c").is_file())

    def test_aic_boot_defers_firmware_probe_until_persistent_storage(self):
        installer = AIC_INSTALLER.read_text(encoding="utf-8")
        helper = AIC_HELPER.read_text(encoding="utf-8")
        service = AIC_SERVICE.read_text(encoding="utf-8")

        self.assertIn("blacklist aic_load_fw", installer)
        self.assertIn("RequiresMountsFor=/var/lib/bc250-control", service)
        self.assertIn("After=bc250-persistence-recovery.service", service)
        self.assertNotIn("network-online.target", service)
        self.assertIn("module_supports_usb_device aic_load_fw", helper)
        self.assertIn("module_supports_usb_device aic8800_fdrv", helper)
        self.assertNotIn("usb_device_has_id a69c 8d80", helper)
        self.assertIn("/sys/bus/usb/drivers_probe", helper)
        self.assertIn("wait_for_aic_runtime", helper)
        self.assertIn("did not transition to a runtime device bound to aic8800_fdrv", helper)
        self.assertIn("BUILD_ZLP_KO", helper)
        self.assertIn("zlp_target_present", helper)
        self.assertIn("pacman -S --noconfirm --needed base-devel", helper)
        self.assertNotIn("pacman -Sy", helper)
        self.assertNotIn("pacman -Sy", installer)
        self.assertIn("temporary Ethernet/USB tethering", helper)

    def test_aic_interrupted_helper_install_preserves_existing_file(self):
        installer = AIC_INSTALLER.read_text(encoding="utf-8")
        function = installer[installer.index("atomic_install() {"):
                             installer.index("repair_kernel_cache_ownership() {")]
        function = function.replace("-o root -g root ", "")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            target = Path(directory) / "helper"
            target.write_text("previous helper\n")
            source.touch()
            harness = function + '\nlog() { :; }\natomic_install "$1" "$2" 0755'
            command = ["bash", "-c", harness, "bash", str(source), str(target)]
            self.assertNotEqual(subprocess.run(command).returncode, 0)
            self.assertEqual(target.read_text(), "previous helper\n")
            source.write_text("new helper\n")
            failed_sync = command.copy()
            failed_sync[2] = "sync() { return 1; }\n" + harness
            self.assertNotEqual(subprocess.run(failed_sync).returncode, 0)
            self.assertEqual(target.read_text(), "previous helper\n")
            subprocess.run(command, check=True)
            self.assertEqual(target.read_text(), "new helper\n")
            self.assertTrue(os.access(target, os.X_OK))
            self.assertEqual(set(Path(directory).iterdir()), {source, target})

        flush = 'sync -f "$ROOT_DATA_DIR" /etc "/usr/lib/modules/$KREL"'
        reload = installer.index('modprobe -r "$module"', installer.index(flush))
        self.assertLess(installer.index(flush), reload)

    def test_aic_zlp_boot_detection_accepts_both_vendors_only(self):
        helper = AIC_HELPER.read_text(encoding="utf-8")
        function = helper[helper.index("zlp_target_present() {") :
                          helper.index("wait_for_aic_runtime() {")]
        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory) / "6-1"
            device.mkdir()
            function = function.replace("/sys/bus/usb/devices", directory)
            for vendor, product, expected in (
                ("a69c", "8d81", 0), ("368b", "8d81", 0),
                ("A69C", "8D81", 0), ("a69c", "8d80", 1),
                ("368b", "8d88", 1), ("1234", "8d81", 1),
            ):
                with self.subTest(vendor=vendor, product=product):
                    (device / "idVendor").write_text(vendor + "\n")
                    (device / "idProduct").write_text(product + "\n")
                    result = subprocess.run(["bash", "-c", function + "\nzlp_target_present"])
                    self.assertEqual(result.returncode, expected)

    def test_aic_waits_for_mode_switch_and_retries_failed_loader(self):
        helper = AIC_HELPER.read_text(encoding="utf-8")
        function = helper[helper.index("wait_for_aic_runtime() {"):
                          helper.index("ROOTFS_WAS_READONLY=0")]
        simulation = """
tick=0
reprobes=0
sleep() { tick=$((tick + 1)); }
log() { :; }
aic_storage_present() { (( tick < 2 )); }
aic_loader_present() { (( tick >= 2 && reprobes == 0 )); }
aic_runtime_ready() { (( reprobes > 0 && tick >= 5 )); }
reprobe_aic_loader() { reprobes=$((reprobes + 1)); }
wait_for_aic_runtime && (( reprobes == 1 && tick == 5 ))
"""
        result = subprocess.run(["bash", "-c", function + simulation])
        self.assertEqual(result.returncode, 0)

        # A device that never leaves loader mode must report failure.
        simulation = """
reprobes=0
sleep() { :; }
log() { :; }
aic_storage_present() { return 1; }
aic_loader_present() { return 0; }
aic_runtime_ready() { return 1; }
reprobe_aic_loader() { reprobes=$((reprobes + 1)); }
! wait_for_aic_runtime && (( reprobes == 5 ))
"""
        result = subprocess.run(["bash", "-c", function + simulation])
        self.assertEqual(result.returncode, 0)

    @unittest.skipUnless(shutil.which("udevadm"), "udevadm unavailable")
    def test_aic_generated_device_rules_parse(self):
        installer = AIC_INSTALLER.read_text()
        rules = installer.split(
            "cat > /etc/udev/rules.d/40-aic8800-modeswitch.rules <<EOF\n", 1
        )[1].split("\nEOF", 1)[0]
        rules = rules.replace("$MODESWITCH_VENDOR", "1111").replace("$MODESWITCH_PRODUCT", "1111")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "40-aic8800-modeswitch.rules"
            path.write_text(rules + "\n")
            subprocess.run(["udevadm", "verify", str(path)], check=True)

    @unittest.skipUnless(shutil.which("cc"), "C compiler unavailable")
    def test_aic_zlp_usb_fallback_excludes_wifi_and_other_devices(self):
        source = (AIC_DRIVER / "aic_zlp_quirk/aic_zlp_quirk.c").read_text()
        defines = "\n".join(re.findall(r"^#define (?:AIC_USB|USB_BT).*", source, re.M))
        predicates = source[source.index("static bool is_aic_bulk_out") :
                            source.index("static void enable_zlp")]
        harness = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
typedef uint16_t u16;
#define PIPE_BULK 3
#define USB_CLASS_WIRELESS_CONTROLLER 0xe0
#define le16_to_cpu(v) (v)
#define READ_ONCE(v) (v)
struct usb_endpoint_descriptor { unsigned bEndpointAddress; };
struct usb_host_interface {
    struct { uint8_t bInterfaceClass, bInterfaceSubClass, bInterfaceProtocol, bNumEndpoints; } desc;
    struct { struct usb_endpoint_descriptor desc; } endpoint[1];
};
struct usb_interface { struct usb_host_interface *cur_altsetting; };
struct usb_device {
    struct { u16 idVendor, idProduct; } descriptor;
    struct usb_interface *intf;
};
struct urb { struct usb_device *dev; unsigned pipe; };
#define usb_pipetype(p) ((p) >> 8)
#define usb_pipeout(p) (!((p) & 0x80))
#define usb_pipeendpoint(p) ((p) & 0xf)
#define usb_ifnum_to_if(d, n) ((d)->intf)
#define usb_endpoint_is_bulk_out(e) (!((e)->bEndpointAddress & 0x80))
#define usb_endpoint_num(e) ((e)->bEndpointAddress & 0xf)
'''
        main = r'''
int main(void) {
    struct usb_host_interface alt = { .desc = {0xe0, 1, 1, 1}, .endpoint = {{{4}}} };
    struct usb_interface intf = { &alt };
    struct usb_device dev = { .descriptor = {0xa69c, 0x8d81}, .intf = &intf };
    struct urb urb = { &dev, (PIPE_BULK << 8) | 4 };
    assert(!is_bluetooth_acl_endpoint(NULL));
    assert(is_bluetooth_acl_endpoint(&urb));
    dev.descriptor.idVendor = 0x368b;
    assert(is_bluetooth_acl_endpoint(&urb));
    urb.pipe = (PIPE_BULK << 8) | 2; /* Wi-Fi OUT endpoint */
    assert(!is_bluetooth_acl_endpoint(&urb));
    urb.pipe = (PIPE_BULK << 8) | 0x84; /* Bluetooth IN endpoint */
    assert(!is_bluetooth_acl_endpoint(&urb));
    urb.pipe = (PIPE_BULK << 8) | 4;
    alt.desc.bInterfaceClass = 0xff;
    assert(!is_bluetooth_acl_endpoint(&urb));
    alt.desc.bInterfaceClass = 0xe0;
    dev.descriptor.idProduct = 0x8d88;
    assert(!is_bluetooth_acl_endpoint(&urb));
    dev.descriptor.idProduct = 0x8d81;
    dev.descriptor.idVendor = 0x1234;
    assert(!is_bluetooth_acl_endpoint(&urb));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "zlp-test"
            subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-x", "c", "-o", str(executable), "-"],
                input=harness + defines + "\n" + predicates + main,
                text=True, check=True,
            )
            subprocess.run([str(executable)], check=True)

    def test_nct6687_source_and_build_are_pinned_and_verified(self):
        fetcher = FAN_FETCHER.read_text(encoding="utf-8")
        installer = FAN_INSTALLER.read_text(encoding="utf-8")
        helper = FAN_HELPER.read_text(encoding="utf-8")

        for source_hash in (
            "ab83ace080e46646a9c807e31177a460902b11661bbbde31ed883261eccf3b45",
            "ed093eb8f14598a0030382d649c8f5917af303b3cf6a6f88a295c686f34c88e2",
            "23449e0ecb0af2145c4253c6f1b1a126eaf2c04e96b3c5757f3f31399b91940e",
            "8177f97513213526df2cf6184d8ff986c675afb514d4e68a404010521b880643",
        ):
            self.assertIn(source_hash, fetcher)
        self.assertIn("ec1030ba7acc32b36723af0c7c9c9aead5e57b54", fetcher)
        self.assertIn('modinfo -F vermagic "$1"', installer)
        self.assertIn('modinfo -F license "$BUILT_KO"', installer)
        self.assertIn('[[ "$selected" -ef "$module" ]]', installer)
        self.assertIn('[[ "$selected" -ef "$INSTALLED_KO" ]]', helper)
        self.assertIn('M="$SOURCE_CACHE"', installer)
        self.assertNotIn('make -C "$SOURCE_CACHE" install', installer)
        self.assertIn("sha256sum -c --quiet source.sha256", helper)

    def test_nct6687_lifecycle_is_boot_recoverable_and_force_is_opt_in(self):
        installer = FAN_INSTALLER.read_text(encoding="utf-8")
        helper = FAN_HELPER.read_text(encoding="utf-8")
        service = FAN_SERVICE.read_text(encoding="utf-8")

        self.assertIn("--force-unknown", installer)
        self.assertIn("FORCE_UNKNOWN=0", installer)
        self.assertIn('options nct6687 force=%s', installer)
        self.assertIn("Refusing to remove an unrecognized module", installer)
        self.assertIn("Installed module integrity check failed", installer)
        self.assertIn("Could not unload nct6687", installer)
        self.assertIn("restore_automatic_fan_control", installer)
        self.assertIn("Firmware automatic mode was not confirmed", installer)
        self.assertIn("pwmN_enable=2", installer)
        self.assertIn("installed_module_valid", helper)
        self.assertIn('insmod "$STAGED_KO" "$MODULE_OPTIONS"', helper)
        self.assertNotIn("pacman", helper)
        self.assertNotIn("make -C", helper)
        self.assertNotIn("network-online.target", service)
        self.assertIn("blacklist nct6683", installer)
        self.assertIn("pacman-key --verify", installer)
        self.assertIn("Pinned source changed during the build", installer)
        self.assertIn("regenerate it from the package whose signature just passed", installer)
        self.assertIn(
            'IFS= read -r prepared_release < "$KDIR/include/config/kernel.release"',
            installer,
        )
        self.assertNotIn('$(<"$KDIR/include/config/kernel.release" 2>/dev/null', installer)
        self.assertIn("NEW_STAGE_PROBED", installer)
        self.assertIn("PREVIOUS_NCT6687_KO", installer)
        self.assertIn("/sys/module/nct6687", installer)
        probe_cleanup = installer[
            installer.index('if ! insmod "$STAGED_KO"') :
            installer.index("NEW_STAGE_PROBED=1")
        ]
        self.assertIn("rmmod nct6687", probe_cleanup)
        self.assertNotIn("modprobe -r nct6687", probe_cleanup)
        self.assertIn("rmmod nct6687", helper)
        self.assertIn("NCT6683/6686/6687 hwmon", helper)
        self.assertIn("Requires=bc250-persistence-recovery.service", service)
        self.assertIn("RequiresMountsFor=/var/lib/bc250-control", service)
        self.assertLess(
            installer.index('insmod "$STAGED_KO"'),
            installer.index('mv "$stage_dir_tmp" "$STAGE_DIR"'),
        )
        self.assertLess(
            installer.index("Installed module integrity check failed"),
            installer.index("systemctl disable --now nct6687-modules.service"),
        )
        self.assertLess(
            helper.index("staged_module_valid"),
            helper.index("modprobe -r nct6683"),
        )

    def test_nct6687_status_accepts_root_only_persistent_source(self):
        source = FAN_INSTALLER.read_text(encoding="utf-8")
        functions = source[: source.index("usage() {")]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            persistent_source = root / "source"
            persistent_source.mkdir(mode=0o000)
            bindir = root / "bin"
            bindir.mkdir()
            stat = bindir / "stat"
            stat.write_text("#!/bin/sh\nprintf '0 700\\n'\n", encoding="utf-8")
            stat.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{bindir}:{env['PATH']}"

            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    functions
                    + '\nROOT_SOURCE=$1\npersistent_source_present',
                    "_",
                    str(persistent_source),
                ],
                env=env,
            )

            self.assertEqual(result.returncode, 0)
            stat.write_text("#!/bin/sh\nprintf '0 777\\n'\n", encoding="utf-8")
            invalid = subprocess.run(
                [
                    "bash",
                    "-c",
                    functions
                    + '\nROOT_SOURCE=$1\npersistent_source_present',
                    "_",
                    str(persistent_source),
                ],
                env=env,
            )
            self.assertNotEqual(invalid.returncode, 0)
        status = source[
            source.index("show_status() {") : source.index("usage() {")
        ]
        self.assertIn("persistent_source_present", status)
        self.assertNotIn('$ROOT_SOURCE/Kbuild', status)

    def test_lifecycle_scripts_parse(self):
        subprocess.run(
            [
                "bash",
                "-n",
                str(AIC_INSTALLER),
                str(FAN_INSTALLER),
                str(FAN_FETCHER),
                str(FAN_HELPER),
                str(AUDIO_INSTALLER),
                str(ROOT / "bc250-audio-fix/install.sh"),
                str(AUDIO_BOOT_CONFIG),
                str(ROOT / "bc250-audio-fix/build.sh"),
                str(AUDIO_CLEAN),
                str(AUDIO_ROLLBACK),
                str(AUDIO_PREREQS),
                str(ROOT / "bc250-audio-fix/fetch-build-deps.sh"),
                str(ROOT / "bc250-audio-fix/build-env.sh"),
                str(ROOT / "bc250-audio-fix/rust-env.sh"),
                str(AUDIO_MKINITCPIO),
                str(HDMI_AC3),
            ],
            check=True,
        )

    def test_audio_build_restores_and_validates_prerequisites(self):
        installer = AUDIO_INSTALLER.read_text(encoding="utf-8")
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        fetcher = (ROOT / "bc250-audio-fix/fetch-sources.sh").read_text(
            encoding="utf-8"
        )
        preparer = (ROOT / "bc250-audio-fix/prepare-kernel.sh").read_text(
            encoding="utf-8"
        )
        environment = (ROOT / "bc250-audio-fix/build-env.sh").read_text(
            encoding="utf-8"
        )
        prerequisites = AUDIO_PREREQS.read_text(encoding="utf-8")

        for entrypoint in (installer, builder, fetcher, preparer):
            self.assertIn('"$HERE/ensure-build-prereqs.sh"', entrypoint)
        self.assertIn("base-devel", prerequisites)
        self.assertIn("/usr/include/bfd.h", prerequisites)
        self.assertIn("/usr/include/dis-asm.h", prerequisites)
        for tool in ("make", "gcc", "ld", "patch", "pahole", "bc", "zstd"):
            self.assertIn(tool, environment)

    def test_audio_rust_toolchain_is_private_and_only_for_rust_source_builds(self):
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        self.assertIn("grep -qx 'CONFIG_RUST=y' \"$OUT/running.config\"", builder)
        self.assertIn('if [ "$RUST_CONFIGURED" = 1 ]; then', builder)
        self.assertNotIn("ensure-build-prereqs.sh\" --rust", builder)
        self.assertLess(
            builder.index('bash "$HERE/fetch-build-deps.sh" --rust'),
            builder.index('source "$HERE/rust-env.sh"'),
        )
        self.assertLess(builder.index('source "$HERE/rust-env.sh"'),
                        builder.index("make rustavailable"))
        self.assertLess(builder.index("make rustavailable"), builder.index("make olddefconfig\n"))
        self.assertIn("CONFIG_DRIFT=$(scripts/diffconfig .config.running .config)", builder)

        # The Rust/LLVM toolchain (~700 MiB) must never be installed into the
        # SteamOS rootfs, which has only a few hundred MiB free.
        prerequisites = AUDIO_PREREQS.read_text(encoding="utf-8")
        for package in ("rust", "rust-src", "rust-bindgen", "clang", "clang-libs", "llvm"):
            self.assertNotRegex(prerequisites, rf"PACKAGES\+?=\([^)]*\b{package}\b")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bindir = root / "bin"
            bindir.mkdir()
            commands = {
                "id": 'printf "%s\\n" "${TEST_UID:-1000}"',
                "sudo": 'printf "sudo %s\\n" "$*"',
                "steamos-readonly": 'printf "disabled\\n"',
                "pacman-key": "exit 0",
                "pacman": 'printf "%s\\n" "$@"\nexit 9',
            }
            for name, command in commands.items():
                executable = bindir / name
                executable.write_text(f"#!/bin/sh\n{command}\n", encoding="utf-8")
                executable.chmod(0o755)
            env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}

            rejected = subprocess.run(
                ["bash", str(AUDIO_PREREQS), "--rust"], env=env,
                capture_output=True, text=True,
            )
            self.assertEqual(rejected.returncode, 2)

            # Only the mocks are on PATH, so base tools are "missing".
            packages = subprocess.run(
                [shutil.which("bash"), str(AUDIO_PREREQS)],
                env={**env, "PATH": str(bindir), "TEST_UID": "0"},
                capture_output=True, text=True,
            )
            self.assertEqual(packages.returncode, 9, packages.stderr)
            installed = set(packages.stdout.splitlines())
            self.assertIn("base-devel", installed)
            self.assertFalse({"rust", "rust-src", "rust-bindgen", "clang", "clang-libs",
                              "llvm-libs", "lld"} & installed)

    def test_diverged_audio_tree_offers_clean_and_retry(self):
        installer = AUDIO_INSTALLER.read_text(encoding="utf-8")
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")

        self.assertIn("die_tree_drift", builder)
        self.assertIn("exit 75", builder)
        self.assertIn("Clean the build tree and retry?", installer)
        self.assertIn('"$HERE/clean.sh" "$@"', installer)
        self.assertIn('"$HERE/fetch-sources.sh" "$@"', installer)
        self.assertLess(
            installer.index('"$HERE/clean.sh" "$@"'),
            installer.rindex('"$HERE/fetch-sources.sh" "$@"'),
        )
        self.assertGreaterEqual(builder.count("die_tree_drift \""), 6)

    def test_dp_audio_uses_stable_tagged_upstream_quirk(self):
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        readme = (ROOT / "bc250-audio-fix/README.md").read_text(encoding="utf-8")
        audio_patch = DP_AUDIO_PATCH.read_text(encoding="utf-8")
        clock_patch = DP_CLOCK_616_PATCH.read_text(encoding="utf-8")

        self.assertIn("ff209cd04845", readme)
        self.assertIn("AMD_APU_IS_CYAN_SKILLFISH2", audio_patch)
        self.assertIn("init_data.flags.ignore_dpref_ss = true", audio_patch)
        self.assertNotIn("dprefclk_ss_percentage", audio_patch)
        self.assertNotIn("ss_on_dprefclk", audio_patch)
        self.assertNotIn("dprefclk_ss_percentage", clock_patch)
        self.assertNotIn("ss_on_dprefclk", clock_patch)
        self.assertIn("AUDIO_PATCH=$HERE/0002-bc250-audio.patch", builder)
        self.assertNotIn("bc250-dp-audio-clock-6.18.patch", builder)
        self.assertIn("superseded blanket DPREF", builder)
        kernel_72 = builder[builder.index("    7.2.*|7.3.*)") :]
        kernel_72 = kernel_72[: kernel_72.index("        ;;")]
        self.assertIn("CLOCK_PATCH=", kernel_72)
        self.assertIn("AUDIO_PATCH=", kernel_72)
        self.assertNotIn("0002-bc250-audio.patch", kernel_72)
        self.assertNotIn("bc250-dp-audio-clock", kernel_72)

    def test_dcn201_dsc_and_pcon_require_explicit_risk_acknowledgement(self):
        driver = AUDIO_INSTALLER.read_text(encoding="utf-8")
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        installer = (ROOT / "bc250-audio-fix/install.sh").read_text(encoding="utf-8")
        toolkit = (ROOT / "bc250-toolkit.sh").read_text(encoding="utf-8")

        acknowledgement = "--acknowledge-dcn201-display-risk"
        self.assertTrue(DCN201_PCON_PATCH.is_file())
        self.assertTrue(DCN201_DSC_PATCH.is_file())
        self.assertIn(acknowledgement, driver)
        self.assertIn(acknowledgement, builder)
        self.assertIn(acknowledgement, installer)
        self.assertIn(acknowledgement, toolkit)
        self.assertIn("DISPLAY_COMPOSITION=stable", builder)
        self.assertIn("DISPLAY_COMPOSITION=dcn201-display-unstable", builder)
        self.assertIn("ATTESTED_COMPOSITION", installer)
        self.assertIn("may cause display instability", toolkit)
        self.assertIn("Building without the experimental DSC/PCON patches.", toolkit)
        self.assertIn('bash "$AUDIO_FIX_SH"\n', toolkit)

    def test_amdgpu_build_integrates_cyan_skillfish_metrics_patches(self):
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        installer = (ROOT / "bc250-audio-fix/install.sh").read_text(encoding="utf-8")
        rollback = AUDIO_ROLLBACK.read_text(encoding="utf-8")
        patch = METRICS_PATCH.read_text(encoding="utf-8")
        gfxclk_patch = GFXCLK_PATCH.read_text(encoding="utf-8")
        metrics_72_patch = METRICS_72_PATCH.read_text(encoding="utf-8")
        gfxclk_72_patch = GFXCLK_72_PATCH.read_text(encoding="utf-8")
        sclk_patch = SCLK_PATCH.read_text(encoding="utf-8")
        eight_core_patch = EIGHT_CORE_METRICS_PATCH.read_text(encoding="utf-8")
        eight_core_616_patch = EIGHT_CORE_METRICS_616_PATCH.read_text(
            encoding="utf-8"
        )
        eight_core_618_patch = EIGHT_CORE_METRICS_618_PATCH.read_text(
            encoding="utf-8"
        )
        ttm_patch = TTM_PATCH.read_text(encoding="utf-8")
        gfx1013_attestation_patch = GFX1013_ATTESTATION_PATCH.read_text(
            encoding="utf-8"
        )
        self.assertIn("bc250-cyan-skillfish-gpu-telemetry.patch", builder)
        self.assertIn("bc250-cyan-skillfish-gfxclk.patch", builder)
        self.assertIn(METRICS_72_PATCH.name, builder)
        self.assertIn(GFXCLK_72_PATCH.name, builder)
        self.assertLess(
            builder.index(str(METRICS_PATCH.name)),
            builder.index(str(GFXCLK_PATCH.name)),
        )
        self.assertIn("bc250-cyan-skillfish-sclk-range.patch", builder)
        self.assertIn(EIGHT_CORE_METRICS_PATCH.name, builder)
        self.assertIn(EIGHT_CORE_METRICS_616_PATCH.name, builder)
        self.assertIn(EIGHT_CORE_METRICS_618_PATCH.name, builder)
        for pattern, variant in (
            ("6.16.*", EIGHT_CORE_METRICS_616_PATCH.name),
            ("6.18.*", EIGHT_CORE_METRICS_618_PATCH.name),
            ("7.2.*|7.3.*", EIGHT_CORE_METRICS_PATCH.name),
        ):
            case_block = builder[builder.index(f"    {pattern})") :]
            case_block = case_block[: case_block.index("        ;;")]
            self.assertIn(f"EIGHT_CORE_PATCH=$HERE/{variant}", case_block)
        self.assertIn("bc250-amdgpu-ttm-null-page-guard.patch", builder)
        self.assertNotIn("TELEMETRY_COMMIT", builder)
        self.assertIn("METRICS_SOURCE_SHA", builder)
        self.assertIn("SCLK_SOURCE_SHA", builder)
        self.assertIn("GRBM_STATUS__GUI_ACTIVE_MASK", patch)
        self.assertIn("AMDGPU_PP_SENSOR_GPU_LOAD", patch)
        self.assertIn("average_gfx_activity", patch)
        self.assertIn("static const struct smu_feature_bits", metrics_72_patch)
        self.assertIn("PPSMC_MSG_GetGfxFrequency", gfxclk_patch)
        self.assertIn("SMU_MSG_GetGfxclkFrequency", gfxclk_patch)
        self.assertIn("cyan_skillfish_get_gfxclk_frequency", gfxclk_patch)
        self.assertIn("return -ERANGE", gfxclk_patch)
        self.assertIn("gpu_metrics->current_gfxclk = gfxclk", gfxclk_patch)
        self.assertNotIn("smu_table->gpu_metrics_table", gfxclk_patch)
        self.assertIn("static const struct smu_feature_bits", gfxclk_72_patch)
        self.assertIn("CYAN_SKILLFISH_SCLK_MIN\t\t\t350", sclk_patch)
        self.assertIn("CYAN_SKILLFISH_SCLK_MAX\t\t\t2230", sclk_patch)
        self.assertIn("SmuMetricsTable_8core_t", eight_core_patch)
        self.assertIn("sizeof(SmuMetrics_8core_t) == 0x11c", eight_core_patch)
        self.assertIn("module_param(bc250_8core_metrics, bool, 0644)", eight_core_patch)
        self.assertIn("sizeof(union cyan_skillfish_metrics)", eight_core_patch)
        for legacy_patch in (eight_core_616_patch, eight_core_618_patch):
            self.assertIn(
                "kzalloc(sizeof(union cyan_skillfish_metrics)", legacy_patch
            )
            self.assertIn(") << 8) /", legacy_patch)
            self.assertIn("SmuMetricsTable_8core_t", legacy_patch)
        self.assertIn("smu_table->gpu_metrics_table", eight_core_616_patch)
        self.assertIn("smu_driver_table_ptr", eight_core_618_patch)
        self.assertIn("kzalloc_obj(union cyan_skillfish_metrics)", eight_core_patch)
        self.assertIn("--fuzz=0", builder)
        self.assertNotIn("table3-probe", builder)
        self.assertNotIn("get_table3_probe", builder)
        for final_hash in (
            "9e6dfc7e46177925a6492bd72baf4c1de80146036eee63ebf3a0f8703bef4006",
            "4eb9a1e6b0647a4afaa405e95ee8f7df87cb09fffe13da9ca539261bc19afc7c",
            "30aa04491228eec97d4c9e0811342fb754ee4991a432fc527bf819bc25be8255",
        ):
            self.assertIn(final_hash, builder)
        self.assertIn("if (ttm->pages[i])", ttm_patch)
        for name in (
            "0001-gfx1013-mmio-pasid-route.patch",
            "0002-gfx1013-compute-gfxoff-guard.patch",
            "0003-gfx1013-scoped-pasid-type0.patch",
        ):
            self.assertIn(name, builder)
        self.assertIn("d3e6dc062c34d2523db0abe5741d1f5b0dea00d9", builder)
        self.assertIn("DryhoppedIPA/bc250-gfx1013-fix", builder)
        self.assertIn("bc250-gfx1013-attestation.patch", builder)
        self.assertIn("bc250_gfx1013_fix", gfx1013_attestation_patch)
        self.assertIn("bc250_amdgpu_revision", gfx1013_attestation_patch)
        self.assertIn('"legacy-telemetry-r1"/"smu-8core-metrics-r1"', builder)
        self.assertIn("smu-8core-metrics-r1", builder)
        self.assertIn("smu-8core-metrics-r1", installer)
        self.assertIn(
            "BC250_AMDGPU_REVISION_ACTIVE",
            AUDIO_INSTALLER.read_text(encoding="utf-8"),
        )
        self.assertIn(".bc250-metrics-fix", installer)
        self.assertIn(".bc250-metrics-fix", rollback)
        self.assertIn(".bc250-gfx1013-fix", installer)
        self.assertIn(".bc250-gfx1013-fix", rollback)
        self.assertIn("amdgpu.gfx1013.attestation", builder)
        self.assertIn("amdgpu.gfx1013.attestation", installer)

    def run_gfxoff_guard_apply(self, function_body):
        """Run build.sh's apply_gfx1013_patch for 0002 against a fixture."""
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        function = re.search(
            r"^apply_gfx1013_patch\(\) \{\n.*?^\}\n", builder, re.M | re.S
        ).group(0)
        call = re.search(
            r"^apply_gfx1013_patch 0002-gfx1013-compute-gfxoff-guard\.patch.*?\n(?=apply_gfx1013_patch 0003)",
            builder,
            re.M | re.S,
        ).group(0)
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp) / "tree"
            source = tree / "drivers/gpu/drm/amd/amdgpu/amdgpu_amdkfd.c"
            source.parent.mkdir(parents=True)
            source.write_text(
                "/* fixture */\n\n" + function_body + "\n", encoding="utf-8"
            )
            cache = Path(temp) / "cache"
            cache.mkdir()
            # Stand-in for the pinned upstream patch: never applies here, so
            # the rebased fallback decides the outcome.
            (cache / "0002-gfx1013-compute-gfxoff-guard.patch").write_text(
                "--- a/drivers/gpu/drm/amd/amdgpu/amdgpu_amdkfd.c\n"
                "+++ b/drivers/gpu/drm/amd/amdgpu/amdgpu_amdkfd.c\n"
                "@@ -1,1 +1,1 @@\n-no such line\n+replacement\n",
                encoding="utf-8",
            )
            script = (
                "set -euo pipefail\n"
                'die_tree_drift() { echo "DRIFT: $*" >&2; exit 75; }\n'
                + function
                + call
            )
            result = subprocess.run(
                ["bash", "-c", script],
                cwd=tree,
                env={
                    **os.environ,
                    "HERE": str(ROOT / "bc250-audio-fix"),
                    "GFX1013_CACHE": str(cache),
                },
                capture_output=True,
                text=True,
            )
            return result, source.read_text(encoding="utf-8")

    def test_gfxoff_guard_falls_back_to_valve_739_rebase(self):
        valve_739 = (
            "void amdgpu_amdkfd_set_compute_idle(struct amdgpu_device *adev, bool idle)\n"
            "{\n"
            "\tenum amd_powergating_state state = idle ? AMD_PG_STATE_GATE : AMD_PG_STATE_UNGATE;\n"
            "\tif (IP_VERSION_MAJ(amdgpu_ip_version(adev, GC_HWIP, 0)) == 11 &&\n"
            "\t    ((adev->mes.kiq_version & AMDGPU_MES_VERSION_MASK) <= 64)) {\n"
            '\t\tpr_debug("GFXOFF is %s\\n", idle ? "enabled" : "disabled");\n'
            "\t\tamdgpu_gfx_off_ctrl(adev, idle);\n"
            "\t} else if ((IP_VERSION_MAJ(amdgpu_ip_version(adev, GC_HWIP, 0)) == 9) &&\n"
            "\t\t(adev->flags & AMD_IS_APU)) {\n"
            "\t}\n"
            "}\n"
        )

        result, source = self.run_gfxoff_guard_apply(valve_739)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(GFX1013_GFXOFF_739_PATCH.name, result.stdout)
        self.assertIn("GFX1013 COMPUTE_GFXOFF_GUARD", source)
        self.assertIn("bool bc250 = adev->pdev->device == 0x13FE;", source)
        self.assertIn("<= 64)) || bc250;", source)
        self.assertNotIn("== 12", source)

    def test_gfxoff_guard_rebase_does_not_apply_to_older_valve_context(self):
        valve_731 = (
            "void amdgpu_amdkfd_set_compute_idle(struct amdgpu_device *adev, bool idle)\n"
            "{\n"
            "\tenum amd_powergating_state state = idle ? AMD_PG_STATE_GATE : AMD_PG_STATE_UNGATE;\n"
            "\tif ((IP_VERSION_MAJ(amdgpu_ip_version(adev, GC_HWIP, 0)) == 11 &&\n"
            "\t    ((adev->mes.kiq_version & AMDGPU_MES_VERSION_MASK) <= 64)) ||\n"
            "\t\t(IP_VERSION_MAJ(amdgpu_ip_version(adev, GC_HWIP, 0)) == 12)) {\n"
            '\t\tpr_debug("GFXOFF is %s\\n", idle ? "enabled" : "disabled");\n'
            "\t\tamdgpu_gfx_off_ctrl(adev, idle);\n"
            "\t}\n"
            "}\n"
        )

        result, source = self.run_gfxoff_guard_apply(valve_731)

        self.assertEqual(result.returncode, 75)
        self.assertIn("DRIFT: GFX1013 compute GFXOFF guard", result.stderr)
        self.assertNotIn("COMPUTE_GFXOFF_GUARD", source)

    def test_builds_use_every_cpu_despite_video_codec_omp_limit(self):
        # video-codec exports OMP_NUM_THREADS=2 system-wide, and plain nproc
        # obeys it, which silently limited every build to two jobs.
        tracked = subprocess.run(
            ["git", "ls-files", "*.sh"],
            cwd=ROOT, check=True, capture_output=True, text=True,
        ).stdout.splitlines()
        for name in tracked:
            path = ROOT / name
            if not path.is_file() or name.startswith("aic8800/src/"):
                continue
            for number, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                if re.search(r"\bnproc\b", line) and not line.lstrip().startswith("#"):
                    with self.subTest(file=name, line=number):
                        self.assertIn("env -u OMP_NUM_THREADS -u OMP_THREAD_LIMIT nproc", line)

        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        self.assertIn('JOBS=${FULL_BUILD_JOBS:-$BUILD_JOBS}', builder)
        self.assertNotIn("JOBS=8", builder)
        self.assertIn('-j"$BUILD_JOBS" M="$MODULE_DIR" modules', builder)
        for script in (
            ROOT / "aic8800/steamdeck-setup.sh",
            ROOT / "aic8800/aic8800-ensure-modules.sh",
        ):
            text = script.read_text(encoding="utf-8")
            self.assertRegex(text, r'make -C "\$DRV" -j"\$\(env -u OMP_NUM_THREADS')
        fan = FAN_INSTALLER.read_text(encoding="utf-8")
        self.assertIn('-j"$(env -u OMP_NUM_THREADS -u OMP_THREAD_LIMIT nproc)"', fan)

    def test_tracked_amdgpu_patches_are_well_formed(self):
        tracked = subprocess.run(
            ["git", "ls-files", "bc250-audio-fix/*.patch"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()

        tracked = [patch for patch in tracked if (ROOT / patch).is_file()]
        self.assertTrue(tracked)
        for patch in tracked:
            with self.subTest(patch=patch):
                result = subprocess.run(
                    ["git", "apply", "--numstat", patch],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_amdgpu_build_integrates_guarded_kfd_runlist_workaround(self):
        builder = (ROOT / "bc250-audio-fix/build.sh").read_text(encoding="utf-8")
        checker = (ROOT / "bc250-audio-fix/check-module.sh").read_text(
            encoding="utf-8"
        )
        patch_616 = KFD_RUNLIST_616_PATCH.read_text(encoding="utf-8")
        patch_618 = KFD_RUNLIST_618_PATCH.read_text(encoding="utf-8")

        self.assertIn(KFD_RUNLIST_616_PATCH.name, builder)
        self.assertIn(KFD_RUNLIST_618_PATCH.name, builder)
        self.assertIn("patch -p1 --fuzz=0", builder)
        self.assertIn("^bc250_flush_by_runlist:", checker)
        self.assertIn('== "smu-8core-metrics-r1"', checker)
        self.assertIn(
            "kfd_flush_tlb(peer_pdd, TLB_FLUSH_HEAVYWEIGHT);", patch_616
        )
        self.assertIn("kfd_flush_tlb(peer_pdd);", patch_618)
        self.assertNotIn("TLB_FLUSH_HEAVYWEIGHT", patch_618)
        for patch in (patch_616, patch_618):
            self.assertIn("module_param(bc250_flush_by_runlist, bool, 0644)", patch)
            self.assertIn("BC250_PCI_DEVICE_ID 0x13FE", patch)
            self.assertIn("IP_VERSION(10, 1, 3)", patch)
            self.assertIn("KFD_SCHED_POLICY_HWS", patch)
            self.assertIn("KFD_SCHED_POLICY_HWS_NO_OVERSUBSCRIPTION", patch)
            self.assertIn("shared_resources.enable_mes", patch)
            self.assertIn("dqm->active_runlist", patch)

    def test_async_compute_scheduler_policy_status_is_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "bc250-amdgpu.cfg"
            grub = root / "grub.cfg"
            keep = root / "bc250-amdgpu.conf"
            cmdline = root / "cmdline"
            config.write_text(
                "# BC-250 AMDGPU scheduler policy managed by "
                "bc250-audio-fix/boot-config.sh.\n"
                "# Required by the GFX1013 async-compute queue repair.\n"
                'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT:-} '
                'amdgpu.sched_policy=2"\n',
                encoding="utf-8",
            )
            grub.write_text(
                "steamenv_boot linux /boot/vmlinuz quiet amdgpu.sched_policy=2\n",
                encoding="utf-8",
            )
            keep.write_text(
                "# Toolkit state preserved by SteamOS atomic updates.\n"
                "# Generated by bc250-update-persistence.sh.\n"
                f"{config}\n"
                "/etc/systemd/system/bc250-persistence-recovery.service\n"
                "/etc/systemd/system/local-fs.target.wants/"
                "bc250-persistence-recovery.service\n"
                "/etc/systemd/system/var-lib-bc250\\x2dcontrol.mount\n"
                "/etc/systemd/system/local-fs.target.wants/"
                "var-lib-bc250\\x2dcontrol.mount\n",
                encoding="utf-8",
            )
            cmdline.write_text(
                "quiet amdgpu.sched_policy=2\n", encoding="utf-8"
            )
            bindir = root / "bin"
            bindir.mkdir()
            stat = bindir / "stat"
            stat.write_text(
                '#!/bin/sh\n[ "$2" = %u ] && { echo 0; exit; }; echo 644\n',
                encoding="utf-8",
            )
            stat.chmod(0o755)
            env = os.environ.copy()
            env.update(
                {
                    "SCHED_CONFIG": str(config),
                    "GRUB_DEFAULT": str(root / "default-grub"),
                    "GRUB_CFG": str(grub),
                    "PROC_CMDLINE": str(cmdline),
                    "SCHED_POLICY_PARAM": str(root / "sched-policy"),
                    "AMDGPU_KEEP_FILE": str(keep),
                    "PATH": f"{bindir}:{env['PATH']}",
                }
            )

            result = subprocess.run(
                ["bash", str(AUDIO_BOOT_CONFIG), "status"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertIn("configured and active", result.stdout)

            grub.write_text(
                "steamenv_boot linux /boot/vmlinuz quiet amdgpu.sched_policy=2\n"
                "steamenv_boot linux /boot/vmlinuz-fallback quiet\n",
                encoding="utf-8",
            )
            invalid = subprocess.run(
                ["bash", str(AUDIO_BOOT_CONFIG), "status"],
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertNotEqual(invalid.returncode, 0)
            self.assertIn("incomplete", invalid.stdout)

    def test_async_compute_install_and_rollback_manage_boot_policy(self):
        installer = (ROOT / "bc250-audio-fix/install.sh").read_text(
            encoding="utf-8"
        )
        rollback = AUDIO_ROLLBACK.read_text(encoding="utf-8")
        cleanup = (ROOT / "bc250-audio-fix/cleanup-other-slot.sh").read_text(
            encoding="utf-8"
        )

        mesh = (ROOT / "bc250-mesh-shader.sh").read_text(encoding="utf-8")
        direct_installer = (ROOT / "bc250-audio-fix/install.sh").read_text(
            encoding="utf-8"
        )
        self.assertNotIn('"$BOOT_CONFIG" install', installer)
        self.assertIn('BC250_FORCE_GRUB_REGEN=1 "$BOOT_CONFIG" policy-remove', direct_installer)
        self.assertLess(
            direct_installer.index('"$BOOT_CONFIG" policy-remove'),
            direct_installer.index(
                '"$MKINITCPIO" "$REL" -p "$PRESET"',
                direct_installer.index('"$BOOT_CONFIG" policy-remove'),
            ),
        )
        self.assertIn('as_root bash "$BOOT_CONFIG" install', mesh)
        self.assertIn('"$BOOT_CONFIG" remove', rollback)
        self.assertIn("BC250_SKIP_GRUB_REGEN=1", cleanup)
        self.assertIn("amdgpu.sched_policy=2", mesh)

    def test_mkinitcpio_ignores_only_stale_blake2b_module_name(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            install_dir = root / "install"
            bindir = root / "bin"
            install_dir.mkdir()
            bindir.mkdir()
            hook = install_dir / "steam-deck"
            hook.write_text(
                "#!/bin/bash\nbuild() {\n    blake2b_generic\n}\n",
                encoding="utf-8",
            )
            hook.chmod(0o755)
            (bindir / "modinfo").write_text(
                "#!/bin/bash\n"
                '[ "${@: -1}" = blake2b ] && { echo "(builtin)"; exit 0; }\n'
                "exit 1\n",
                encoding="utf-8",
            )
            (bindir / "mkinitcpio").write_text(
                "#!/bin/bash\n"
                'resolved=$(PATH="$MKINITCPIO_INSTALL" command -v steam-deck)\n'
                'grep -Fq "blake2b_generic?" "$resolved"\n'
                'printf "%s\\n" "$resolved" > "$CALL_LOG"\n',
                encoding="utf-8",
            )
            (bindir / "modinfo").chmod(0o755)
            (bindir / "mkinitcpio").chmod(0o755)
            call_log = root / "call-log"
            env = os.environ.copy()
            env.update(
                {
                    "PATH": f"{bindir}:{env['PATH']}",
                    "MKINITCPIO_INSTALL": str(install_dir),
                    "CALL_LOG": str(call_log),
                }
            )

            result = subprocess.run(
                ["bash", str(AUDIO_MKINITCPIO), "7.2-test", "-p", "test"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertIn("stale SteamOS blake2b_generic request", result.stdout)
            self.assertNotEqual(Path(call_log.read_text().strip()), hook)
            self.assertIn("blake2b_generic\n", hook.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
