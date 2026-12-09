#!/usr/bin/env python3
"""Tests for the Trainer's main toolkit release updater."""

import importlib.util
import io
import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
UPDATER_PATH = ROOT / "scripts/toolkit-update.py"
SPEC = importlib.util.spec_from_file_location("toolkit_update", UPDATER_PATH)
UPDATER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPDATER)


def release(tag, draft=False, prerelease=False):
    archive_name = "bc250-steamos-toolkit-{}.zip".format(tag)
    assets = []
    for name, size in ((archive_name, 1234), (archive_name + ".sha256", 85)):
        assets.append(
            {
                "name": name,
                "size": size,
                "state": "uploaded",
                "digest": "sha256:" + "a" * 64,
                "browser_download_url": UPDATER.expected_asset_url(tag, name),
            }
        )
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "assets": assets,
    }


def add_member(archive, name, content=b"", mode=stat.S_IFREG | 0o644):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = mode << 16
    archive.writestr(info, content)


def write_install(directory, version):
    directory.mkdir()
    (directory / "VERSION").write_text(version + "\n", encoding="ascii")
    launcher = directory / "bc250-toolkit.sh"
    launcher.write_text("#!/usr/bin/env bash\n", encoding="ascii")
    launcher.chmod(0o755)


class ToolkitUpdateTests(unittest.TestCase):
    def test_selects_latest_stable_main_release(self):
        selected = UPDATER.select_release(
            [
                release("v1.9.0"),
                release("trainer-v99.0.0"),
                release("v2.0.0", draft=True),
                release("v1.10.0"),
                release("v3.0.0", prerelease=True),
            ]
        )
        self.assertEqual(selected["tag_name"], "v1.10.0")

    def test_requires_exact_toolkit_archive_and_checksum(self):
        archive, checksum = UPDATER.select_release_assets(release("v2.3.4"))
        self.assertEqual(archive["name"], "bc250-steamos-toolkit-v2.3.4.zip")
        self.assertEqual(checksum["name"], archive["name"] + ".sha256")

    def test_check_compares_semantic_versions(self):
        with tempfile.TemporaryDirectory() as temporary:
            installation = Path(temporary) / "bc250-steamos"
            write_install(installation, "v1.9.0")
            status = UPDATER.check_for_update(
                installation.resolve(), [release("v1.10.0")]
            )
            self.assertEqual(status["currentVersion"], "v1.9.0")
            self.assertEqual(status["latestVersion"], "v1.10.0")
            self.assertTrue(status["updateAvailable"])

    def test_check_and_install_report_foreign_ownership_before_fetching(self):
        with tempfile.TemporaryDirectory() as temporary:
            installation = Path(temporary) / "bc250-steamos"
            write_install(installation, "v1.9.0")
            manager = installation / "bc250-cu-live-manager.sh"
            manager.touch()
            build = installation / ".build" / "umr"
            build.mkdir(parents=True)
            original_lstat = Path.lstat

            def lstat(path):
                metadata = original_lstat(path)
                return mock.Mock(
                    st_uid=0 if path in (manager, build) else 1000,
                    st_mode=metadata.st_mode,
                )

            with mock.patch.object(Path, "lstat", autospec=True, side_effect=lstat), \
                    mock.patch.object(UPDATER.os, "geteuid", return_value=1000), \
                    mock.patch.object(UPDATER, "fetch_releases") as fetch:
                for operation in (
                    lambda: UPDATER.check_for_update(installation),
                    lambda: UPDATER.install_update(installation, "v1.10.0"),
                ):
                    with self.assertRaises(UPDATER.UpdateError) as raised:
                        operation()
                    message = str(raised.exception)
                    self.assertIn("'bc250-cu-live-manager.sh' (owned by root)", message)
                    self.assertIn("'.build/umr' (owned by root)", message)
                    self.assertIn("retry without sudo", message)
                fetch.assert_not_called()
            self.assertEqual((installation / "VERSION").read_text(), "v1.9.0\n")

    def test_replacement_checks_directory_access_before_moving_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "bc250-steamos"
            replacement = root / "staged"
            write_install(target, "v1.0.0")
            write_install(replacement, "v2.0.0")
            restricted = target / "nested"
            restricted.mkdir()
            original_access = os.access

            def access(path, mode):
                return path != restricted and original_access(path, mode)

            with mock.patch.object(UPDATER.os, "access", side_effect=access):
                with self.assertRaisesRegex(UPDATER.UpdateError, "nested.*directory permissions"):
                    UPDATER.replace_installation(target, replacement)
            self.assertEqual((target / "VERSION").read_text(), "v1.0.0\n")
            self.assertEqual((replacement / "VERSION").read_text(), "v2.0.0\n")
            self.assertEqual(list(root.glob(".bc250-steamos.previous-*")), [])

    def test_permission_check_does_not_follow_symlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            installation = root / "bc250-steamos"
            write_install(installation, "v1.0.0")
            external = root / "external"
            external.mkdir()
            (external / "file").touch()
            (installation / "external-link").symlink_to(external)
            (installation / "broken-link").symlink_to(root / "missing")
            original_lstat = Path.lstat

            def lstat(path):
                self.assertNotIn("external-link", path.parts[:-1])
                self.assertNotIn(external, (path, *path.parents))
                return original_lstat(path)

            with mock.patch.object(Path, "lstat", autospec=True, side_effect=lstat):
                UPDATER.check_installation_permissions(installation)

    def test_check_env_format_is_safe_for_cli_parser(self):
        result = {
            "currentVersion": "v1.9.0",
            "latestVersion": "v1.10.0",
            "updateAvailable": True,
        }
        self.assertEqual(
            UPDATER.format_check_env(result).splitlines(),
            ["CURRENT_VERSION=v1.9.0", "LATEST_VERSION=v1.10.0", "UPDATE_AVAILABLE=1"],
        )

    def test_release_notes_show_selected_release_body_and_canonical_link(self):
        latest = release("v1.10.0")
        latest["body"] = "## Fixes\r\n- Fix Decky installation.\n- Improve updates."
        output = UPDATER.release_notes("v1.9.0", "v1.10.0", [release("v1.9.0"), latest])
        self.assertIn("Patch notes for v1.10.0:", output)
        self.assertIn("## Fixes\n- Fix Decky installation.\n- Improve updates.", output)
        self.assertIn(
            "https://github.com/keyboardspecialist/bc250-steamos/releases/tag/v1.10.0",
            output,
        )

    def test_release_notes_handle_missing_or_empty_bodies(self):
        for body in (None, "", " \n\t", "\x00\x07", 123):
            with self.subTest(body=body):
                latest = release("v1.10.0")
                latest["body"] = body
                output = UPDATER.release_notes("v1.9.0", "v1.10.0", [latest])
                self.assertIn("No patch notes were published", output)

    def test_release_notes_remove_terminal_controls_and_limit_output(self):
        latest = release("v1.10.0")
        latest["body"] = "Fix\x1b[2J\x00\x07\x9b\u202e\n\tDetails"
        output = UPDATER.release_notes("v1.9.0", "v1.10.0", [latest])
        for control in ("\x1b", "\x00", "\x07", "\x9b", "\u202e"):
            self.assertNotIn(control, output)
        self.assertIn("\n\tDetails", output)

        latest["body"] = "x" * (UPDATER.MAX_RELEASE_NOTES_CHARS + 1)
        output = UPDATER.release_notes("v1.9.0", "v1.10.0", [latest])
        self.assertIn("x" * UPDATER.MAX_RELEASE_NOTES_CHARS, output)
        self.assertNotIn("x" * (UPDATER.MAX_RELEASE_NOTES_CHARS + 1), output)
        self.assertIn("Patch notes truncated", output)
        self.assertTrue(output.endswith("/releases/tag/v1.10.0"))

    def test_release_notes_reject_changed_release(self):
        with self.assertRaisesRegex(UPDATER.UpdateError, "release changed"):
            UPDATER.release_notes("v1.8.0", "v1.9.0", [release("v1.10.0")])

    def test_release_notes_include_all_missed_releases_oldest_first(self):
        releases = [release("v0.34.{}".format(patch)) for patch in range(8, 0, -1)]
        for item in releases:
            item["body"] = "- Changes in {}".format(item["tag_name"])
        output = UPDATER.release_notes("v0.34.2", "v0.34.8", releases)
        self.assertIn("v0.34.2 -> v0.34.8 (oldest first)", output)
        positions = []
        for patch in range(3, 9):
            tag = "v0.34.{}".format(patch)
            positions.append(output.index("Patch notes for {}:".format(tag)))
            self.assertIn("- Changes in {}".format(tag), output)
            self.assertIn("/releases/tag/{}".format(tag), output)
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("Patch notes for v0.34.2:", output)
        self.assertNotIn("Patch notes for v0.34.1:", output)

    def test_release_notes_use_semantic_order_and_exclude_nonstable_releases(self):
        releases = [
            release("v1.10.0"), release("v1.9.9"), release("v1.9.0"),
            release("v1.8.0"), release("v1.9.5", draft=True),
            release("v1.9.6", prerelease=True), release("trainer-v99.0.0"),
            release("v2.0.0", draft=True), release("v1.9.7-rc1"),
            {"tag_name": None}, None,
        ]
        output = UPDATER.release_notes("v1.9.0", "v1.10.0", releases)
        self.assertLess(
            output.index("Patch notes for v1.9.9:"),
            output.index("Patch notes for v1.10.0:"),
        )
        self.assertEqual(output.count("Patch notes for "), 2)
        self.assertNotIn("trainer-", output)
        self.assertNotIn("v1.9.5", output)
        self.assertNotIn("v1.9.6", output)
        self.assertNotIn("v1.9.7-rc1", output)

    def test_release_notes_include_releases_from_later_api_pages(self):
        first_page = [release("v0.34.8")] + [release("trainer-v0.1.0")] * 99
        second_page = [release("v0.34.3"), release("v0.34.2")]
        with mock.patch.object(
            UPDATER, "fetch_release_page", side_effect=[first_page, second_page]
        ) as fetch_page:
            output = UPDATER.release_notes("v0.34.2", "v0.34.8")
        self.assertEqual(fetch_page.call_args_list, [mock.call(1), mock.call(2)])
        self.assertLess(
            output.index("Patch notes for v0.34.3:"),
            output.index("Patch notes for v0.34.8:"),
        )
        self.assertEqual(output.count("Patch notes for "), 2)

    def test_missing_or_long_intermediate_notes_do_not_hide_later_releases(self):
        missing = release("v0.34.3")
        long_notes = release("v0.34.4")
        long_notes["body"] = "x" * (UPDATER.MAX_RELEASE_NOTES_CHARS + 1)
        latest = release("v0.34.8")
        latest["body"] = "- Latest fix"
        output = UPDATER.release_notes("v0.34.2", "v0.34.8", [latest, missing, long_notes])
        self.assertIn("Patch notes for v0.34.3:\n\nNo patch notes were published", output)
        self.assertIn("Patch notes truncated", output)
        self.assertIn("/releases/tag/v0.34.4", output)
        self.assertIn("Patch notes for v0.34.8:\n\n- Latest fix", output)

    def test_release_notes_reject_invalid_or_nonupgrade_ranges_before_fetching(self):
        for current, expected in (
            ("v0.34.2", "v0.34.2"), ("v0.34.8", "v0.34.2"),
            ("bad", "v0.34.8"), ("v0.34.2", "bad"),
        ):
            with self.subTest(current=current, expected=expected), \
                    mock.patch.object(UPDATER, "fetch_releases") as fetch:
                with self.assertRaises(UPDATER.UpdateError):
                    UPDATER.release_notes(current, expected)
                fetch.assert_not_called()

    def test_notes_command_prints_text_without_installing(self):
        latest = release("v1.10.0")
        latest["body"] = "- Fix Decky installation."
        intermediate = release("v1.9.1")
        intermediate["body"] = "- Intermediate fix."
        output = io.StringIO()
        with mock.patch.object(UPDATER.sys, "argv", [
            str(UPDATER_PATH), "notes", "--expected-version", "v1.10.0",
            "--current-version", "v1.9.0",
        ]), mock.patch.object(UPDATER.os, "geteuid", return_value=1000), \
                mock.patch.object(UPDATER, "fetch_releases", return_value=[latest, intermediate]), \
                mock.patch.object(UPDATER, "install_update") as install, \
                mock.patch.object(UPDATER.sys, "stdout", output):
            self.assertEqual(UPDATER.main(), 0)
        self.assertIn("- Fix Decky installation.", output.getvalue())
        self.assertIn("- Intermediate fix.", output.getvalue())
        install.assert_not_called()

    def test_safe_extract_validates_layout_and_release_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "toolkit.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                add_member(archive, "bc250-steamos/", mode=stat.S_IFDIR | 0o755)
                add_member(archive, "bc250-steamos/VERSION", b"v2.0.0\n")
                add_member(
                    archive,
                    "bc250-steamos/bc250-toolkit.sh",
                    b"#!/usr/bin/env bash\n",
                    stat.S_IFREG | 0o755,
                )
            extracted = UPDATER.safe_extract(
                archive_path, root / "extracted", "v2.0.0"
            )
            self.assertEqual(
                (extracted / "VERSION").read_text(encoding="ascii"), "v2.0.0\n"
            )
            self.assertTrue((extracted / "bc250-toolkit.sh").stat().st_mode & stat.S_IXUSR)

    def test_safe_extract_rejects_traversal_and_links(self):
        cases = (
            ("bc250-steamos/../escape", stat.S_IFREG | 0o644),
            ("bc250-steamos/bc250-toolkit.sh", stat.S_IFLNK | 0o777),
        )
        for unsafe_name, mode in cases:
            with self.subTest(name=unsafe_name), tempfile.TemporaryDirectory() as temporary:
                archive_path = Path(temporary) / "unsafe.zip"
                with zipfile.ZipFile(archive_path, "w") as archive:
                    add_member(archive, unsafe_name, b"unsafe", mode)
                with self.assertRaises(UPDATER.UpdateError):
                    UPDATER.safe_extract(
                        archive_path, Path(temporary) / "extracted", "v2.0.0"
                    )

    def test_replacement_is_transactional_and_preserves_install_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "bc250-steamos"
            replacement = root / "staged"
            write_install(target, "v1.0.0")
            (target / "old-file").write_text("old", encoding="ascii")
            write_install(replacement, "v2.0.0")
            original_inode = target.stat().st_ino
            previous_cwd = Path.cwd()
            os.chdir(target)
            try:
                UPDATER.replace_installation(target, replacement)
                self.assertTrue(Path.cwd().samefile(target))
            finally:
                os.chdir(previous_cwd)
            self.assertEqual(target.stat().st_ino, original_inode)
            self.assertEqual((target / "VERSION").read_text(encoding="ascii"), "v2.0.0\n")
            self.assertFalse((target / "old-file").exists())
            self.assertFalse(replacement.exists())
            self.assertEqual(list(root.glob(".bc250-steamos.previous-*")), [])

    def test_replacement_failure_restores_previous_install(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "bc250-steamos"
            replacement = root / "staged"
            write_install(target, "v1.0.0")
            (target / "old-file").write_text("old", encoding="ascii")
            write_install(replacement, "v2.0.0")
            original_replace = os.replace
            failed_source = replacement / "bc250-toolkit.sh"

            def fail_during_activation(source, destination):
                if Path(source) == failed_source:
                    raise OSError("injected activation failure")
                return original_replace(source, destination)

            with mock.patch.object(
                UPDATER.os, "replace", side_effect=fail_during_activation
            ):
                with self.assertRaises(UPDATER.UpdateError):
                    UPDATER.replace_installation(target, replacement)

            self.assertEqual(
                (target / "VERSION").read_text(encoding="ascii"), "v1.0.0\n"
            )
            self.assertEqual((target / "old-file").read_text(encoding="ascii"), "old")
            self.assertEqual(
                (replacement / "VERSION").read_text(encoding="ascii"), "v2.0.0\n"
            )
            self.assertTrue((replacement / "bc250-toolkit.sh").exists())
            self.assertEqual(list(root.glob(".bc250-steamos.previous-*")), [])


if __name__ == "__main__":
    unittest.main()
