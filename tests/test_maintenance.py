import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Dict, Tuple


ROOT = Path(__file__).resolve().parents[1]
MAINTENANCE = ROOT / "bc250-maintenance.sh"


class MaintenanceTests(unittest.TestCase):
    def make_environment(self, directory: Path) -> Tuple[Dict[str, str], Path]:
        call_log = directory / "calls"
        bindir = directory / "bin"
        bindir.mkdir()
        sudo = bindir / "sudo"
        sudo.write_text(
            '#!/bin/sh\n[ "${1:-}" != rm ] || exit 0\nexec "$@"\n',
            encoding="utf-8",
        )
        sudo.chmod(0o755)

        env = os.environ.copy()
        env["HOME"] = str(directory / "home")
        env["XDG_STATE_HOME"] = str(directory / "state")
        env["PATH"] = f"{bindir}:{env['PATH']}"
        env["CALL_LOG"] = str(call_log)

        scripts = {
            "POWER_SH": "power",
            "RAM_SH": "ram",
            "SWAP_SH": "swap",
            "SLEEP_SH": "sleep",
            "COMPUTE_SH": "compute",
            "CEC_SH": "cec",
            "HDMI_AC3_SH": "ac3",
            "STORAGE_SH": "storage",
            "AIC_SH": "aic",
            "FAN_SH": "fan",
            "AUDIO_SH": "audio",
            "MESH_SH": "mesh",
            "HELIXSR_SH": "helixsr",
            "VIDEO_CODEC_SH": "video-codec",
            "PROTON_SH": "proton",
            "DECKY_SH": "decky",
            "DESKTOP_SH": "desktop",
            "TRAINER_SH": "trainer",
            "COOLERCONTROL_SH": "coolercontrol",
        }
        for variable, name in scripts.items():
            script = directory / f"{name}.sh"
            status_json = (
                "  status-json) [ \"${ALL_NOT_INSTALLED:-0}\" != 1 ] || "
                "echo '{\"runtimeState\":\"not-installed\",\"nativeMeshState\":\"not-installed\"}'; "
                "[ \"${ALL_NOT_INSTALLED:-0}\" = 1 ] || "
                "echo '{\"runtimeState\":\"ready\",\"nativeMeshState\":\"ready\"}'; exit 0 ;;\n"
                if name == "mesh"
                else ""
            )
            uninstall_log = (
                'if [[ "${2:-}" == --native-mesh ]]; then printf "%s\\n" "native-mesh:uninstall" >> "$CALL_LOG"; exit 0; fi; '
                if name == "mesh"
                else ""
            )
            script.write_text(
                "#!/usr/bin/env bash\n"
                "case \"${1:-}\" in\n"
                "  status|installed|probe) [ \"${ALL_NOT_INSTALLED:-0}\" = 1 ] && exit 1; echo installed; exit 0 ;;\n"
                f"{status_json}"
                f'  uninstall) {uninstall_log}printf "%s\\n" "{name}:uninstall" >> "$CALL_LOG"; '
                f'[ "${{FAIL_COMPONENT:-}}" != "{name}" ] || exit "${{FAIL_CODE:-9}}" ;;\n'
                f'  purge) printf "%s\\n" "{name}:purge" >> "$CALL_LOG" ;;\n'
                f'  uninstall-legacy) printf "%s\\n" "{name}:uninstall-legacy" >> "$CALL_LOG" ;;\n'
                "  *) exit 2 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            script.chmod(0o755)
            env[variable] = str(script)

        flatpak_trainer = directory / "trainer-flatpak.sh"
        flatpak_trainer.write_text(
            "#!/usr/bin/env bash\n"
            "case \"${1:-}\" in\n"
            "  status) [ \"${FLATPAK_TRAINER_INSTALLED:-0}\" = 1 ] ;;\n"
            '  uninstall) printf "%s\\n" "trainer-flatpak:uninstall" >> "$CALL_LOG" ;;\n'
            "  *) exit 2 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        flatpak_trainer.chmod(0o755)
        env["TRAINER_FLATPAK_SH"] = str(flatpak_trainer)
        env["BC250_SERVICE_CLIENT_DIR"] = str(directory / "service-clients")

        persistence = directory / "persistence.sh"
        persistence.write_text(
            '#!/usr/bin/env bash\nprintf "persistence:%s\\n" "$*" >> "$CALL_LOG"\n',
            encoding="utf-8",
        )
        persistence.chmod(0o755)
        env["PERSISTENCE_SH"] = str(persistence)

        audio_clean = directory / "audio-clean.sh"
        audio_clean.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        audio_clean.chmod(0o755)
        env["AUDIO_CLEAN_SH"] = str(audio_clean)
        return env, call_log

    def test_help_documents_preserving_uninstall_and_purge(self):
        result = subprocess.run(
            ["bash", str(MAINTENANCE), "help"],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("uninstall COMPONENT|all", result.stdout)
        self.assertIn("preserves settings and persistent data", result.stdout)
        self.assertIn("purge", result.stdout)

    def make_feature_journal(self, env, component):
        journal = Path(env["XDG_STATE_HOME"]) / "bc250-toolkit/features.json"
        journal.parent.mkdir(parents=True, mode=0o700)
        journal.write_text(json.dumps({"schemaVersion": 1, "features": {
            component: {"firstSeen": "2026-11-01", "lastSeen": "2026-11-01"}
        }}))
        journal.chmod(0o600)
        return journal

    def test_successful_uninstall_forgets_feature_but_failure_preserves_it(self):
        for failed in (False, True):
            with self.subTest(failed=failed), tempfile.TemporaryDirectory() as temporary:
                env, call_log = self.make_environment(Path(temporary))
                journal = self.make_feature_journal(env, "fan")
                if failed:
                    env["FAIL_COMPONENT"] = "fan"
                result = subprocess.run(
                    ["bash", str(MAINTENANCE), "uninstall", "fan", "--yes"],
                    capture_output=True, text=True, env=env,
                )
                self.assertEqual(result.returncode == 0, not failed, result.stderr)
                self.assertEqual("fan" in json.loads(journal.read_text())["features"], failed)

    def test_repair_cli_uses_only_tracked_broken_component_and_verifies_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            env, call_log = self.make_environment(directory)
            self.make_feature_journal(env, "fan")
            marker = directory / "repaired"
            env["REPAIR_MARKER"] = str(marker)
            Path(env["FAN_SH"]).write_text(
                '#!/bin/bash\ncase "$1" in\n'
                'status) test -f "$REPAIR_MARKER" ;;\n'
                'install) echo fan:install >> "$CALL_LOG"; touch "$REPAIR_MARKER" ;;\n'
                '*) exit 2 ;;\nesac\n'
            )
            result = subprocess.run(
                ["bash", str(MAINTENANCE), "repair", "fan", "--yes"],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(call_log.read_text().splitlines(), ["fan:install"])
            self.assertIn("fan: healthy", result.stdout)

    def test_failed_persistence_cleanup_does_not_forget_feature_or_remove_storage(self):
        with tempfile.TemporaryDirectory() as temporary:
            env, call_log = self.make_environment(Path(temporary))
            journal = self.make_feature_journal(env, "fan")
            Path(env["PERSISTENCE_SH"]).write_text(
                '#!/bin/bash\n[[ "$*" != "remove fan" ]] || exit 9\n'
            )
            result = subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "all", "--yes"],
                capture_output=True, text=True, env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("fan", json.loads(journal.read_text())["features"])
            self.assertNotIn("storage:uninstall", call_log.read_text())

    def test_status_and_plan_are_read_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            env, call_log = self.make_environment(Path(temporary))
            status = subprocess.run(
                ["bash", str(MAINTENANCE), "status"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            plan = subprocess.run(
                ["bash", str(MAINTENANCE), "plan", "all"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(status.stdout.count("installed"), 20)
            self.assertIn("HelixSR game upscaler", status.stdout)
            self.assertIn("Saved tuning profiles", plan.stdout)
            self.assertFalse(call_log.exists())

    def test_uninstall_all_uses_dependency_safe_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            env, call_log = self.make_environment(Path(temporary))
            subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "all", "--yes"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                [
                    "trainer:uninstall",
                    "desktop:uninstall",
                    "decky:uninstall",
                    "coolercontrol:uninstall",
                    "persistence:remove coolercontrol",
                    "cec:uninstall",
                    "persistence:remove cec",
                    "ac3:uninstall",
                    "sleep:uninstall",
                    "power:uninstall",
                    "persistence:remove power",
                    "ram:uninstall",
                    "persistence:remove ram",
                    "swap:uninstall",
                    "persistence:remove swap",
                    "compute:uninstall",
                    "persistence:remove compute",
                    "proton:uninstall",
                    "helixsr:uninstall",
                    "native-mesh:uninstall",
                    "video-codec:uninstall",
                    "mesh:uninstall",
                    "audio:uninstall",
                    "fan:uninstall",
                    "persistence:remove fan",
                    "aic:uninstall",
                    "persistence:remove aic",
                    "persistence:remove all",
                    "storage:uninstall",
                ],
            )

    def test_noninteractive_uninstall_requires_explicit_yes(self):
        with tempfile.TemporaryDirectory() as temporary:
            env, call_log = self.make_environment(Path(temporary))
            result = subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "desktop"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("use --yes", result.stderr)
            self.assertFalse(call_log.exists())

    def test_flatpak_only_trainer_is_detected_and_uninstalled(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env, call_log = self.make_environment(root)
            native = root / "trainer.sh"
            native.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            native.chmod(0o755)
            env["FLATPAK_TRAINER_INSTALLED"] = "1"

            status = subprocess.run(
                ["bash", str(MAINTENANCE), "status"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertIn("BC250 Trainer", status.stdout)
            subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "trainer", "--yes"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                ["trainer-flatpak:uninstall"],
            )

    def test_legacy_cracktro_marker_is_detected_and_released(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env, call_log = self.make_environment(root)
            clients = Path(env["BC250_SERVICE_CLIENT_DIR"])
            clients.mkdir()
            (clients / f"cracktro.{os.getuid()}").touch()

            subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "trainer", "--yes"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(
                call_log.read_text(encoding="utf-8").splitlines(),
                ["trainer:uninstall", "trainer:uninstall-legacy"],
            )

    def test_failed_component_keeps_persistence_and_blocks_storage_teardown(self):
        with tempfile.TemporaryDirectory() as temporary:
            env, call_log = self.make_environment(Path(temporary))
            env["FAIL_COMPONENT"] = "power"
            result = subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "all", "--yes"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            calls = call_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("power:uninstall", calls)
            self.assertNotIn("persistence:remove power", calls)
            self.assertNotIn("persistence:remove all", calls)
            self.assertNotIn("storage:uninstall", calls)
            self.assertIn("aic:uninstall", calls)

    def test_failed_helixsr_rollback_blocks_shared_storage_cleanup(self):
        with tempfile.TemporaryDirectory() as temporary:
            env, call_log = self.make_environment(Path(temporary))
            env["FAIL_COMPONENT"] = "helixsr"
            result = subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "all", "--yes"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            calls = call_log.read_text(encoding="utf-8").splitlines()
            self.assertLess(calls.index("helixsr:uninstall"), calls.index("mesh:uninstall"))
            self.assertNotIn("persistence:remove all", calls)
            self.assertNotIn("storage:uninstall", calls)

    def test_purge_refuses_helixsr_records_when_helper_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env, call_log = self.make_environment(root)
            record = root / "home/.local/share/bc250-mesh-shader/helixsr/installs/bad-record"
            record.mkdir(parents=True)
            env["HELIXSR_SH"] = str(root / "missing-helixsr.sh")
            env["ALL_NOT_INSTALLED"] = "1"

            result = subprocess.run(
                ["bash", str(MAINTENANCE), "purge", "--yes"],
                capture_output=True,
                text=True,
                env=env,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Installed or partial components remain", result.stderr)
            self.assertTrue(record.is_dir())
            self.assertFalse(call_log.exists())

    def test_purge_runs_mesh_safety_cleanup_before_storage_purge(self):
        source = MAINTENANCE.read_text(encoding="utf-8")
        purge = source[source.index("purge_preserved_data() {") : source.index("tui_show_cursor() {")]
        self.assertLess(
            purge.index('bash "$MESH_SH" purge'),
            purge.index('sudo bash "$STORAGE_SH" purge --yes'),
        )

    def test_pending_swap_removal_blocks_storage_teardown(self):
        with tempfile.TemporaryDirectory() as temporary:
            env, call_log = self.make_environment(Path(temporary))
            env["FAIL_COMPONENT"] = "swap"
            env["FAIL_CODE"] = "75"
            result = subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "all", "--yes"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            calls = call_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("swap:uninstall", calls)
            self.assertNotIn("persistence:remove swap", calls)
            self.assertNotIn("persistence:remove all", calls)
            self.assertNotIn("storage:uninstall", calls)

    def test_native_mesh_artifacts_are_detected_and_removed_before_global_radv(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            env, call_log = self.make_environment(root)
            mesh = root / "mesh.sh"
            mesh.write_text(
                "#!/usr/bin/env bash\n"
                "if [[ \"${1:-}\" == status-json ]]; then printf '%s\\n' '{\"runtimeState\":\"ready\",\"nativeMeshState\":\"invalid\"}'; exit 0; fi\n"
                "if [[ \"$*\" == \"uninstall --native-mesh\" ]]; then printf '%s\\n' native-mesh:uninstall >> \"$CALL_LOG\"; exit 0; fi\n"
                "if [[ \"${1:-}\" == uninstall ]]; then printf '%s\\n' mesh:uninstall >> \"$CALL_LOG\"; exit 0; fi\n"
                "exit 2\n",
                encoding="utf-8",
            )
            compatibility_tool = (
                Path(env["HOME"])
                / ".local/share/Steam/compatibilitytools.d/BC250-R2"
            )
            compatibility_tool.mkdir(parents=True)

            status = subprocess.run(
                ["bash", str(MAINTENANCE), "status"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertIn("BC250 RADV R2:               partial", status.stdout)

            subprocess.run(
                ["bash", str(MAINTENANCE), "uninstall", "all", "--yes"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            calls = call_log.read_text(encoding="utf-8").splitlines()
            self.assertLess(calls.index("native-mesh:uninstall"), calls.index("mesh:uninstall"))

    def test_scripts_parse(self):
        subprocess.run(
            ["bash", "-n", str(MAINTENANCE), str(ROOT / "bc250-storage.sh")],
            check=True,
        )


if __name__ == "__main__":
    unittest.main()
