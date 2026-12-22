import functools
import http.server
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FETCHER = ROOT / "fetch-steamos-package.sh"
SOURCE_FETCHER = ROOT / "bc250-audio-fix/fetch-sources.sh"
WIFI_MAKEFILE = ROOT / "aic8800/src/USB/driver_fw/drivers/aic8800/Makefile"
WIFI_MODULES = ("aic_load_fw", "aic8800_fdrv", "aic_zlp_quirk")
RELEASE = "6.16.12-valve24.5-1-neptune-616-gb2f7cfe85e45"
PACKAGE = "linux-neptune-616-headers-6.16.12.valve24.5-1-x86_64.pkg.tar.zst"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, _format, *args):
        pass

    def do_HEAD(self):
        if self.path.startswith("/jupiter-broken/"):
            self.send_error(500)
            return
        super().do_HEAD()


class HeaderFetchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        package_dir = self.root / "mirror/jupiter-3.8.1x/os/x86_64"
        package_dir.mkdir(parents=True)

        payload = (
            self.root / "payload/usr/lib/modules" / RELEASE / "build/include/config"
        )
        payload.mkdir(parents=True)
        (payload / "kernel.release").write_text(RELEASE + "\n", encoding="ascii")
        subprocess.run(
            ["tar", "--zstd", "-cf", str(package_dir / PACKAGE), "-C", str(self.root / "payload"), "usr"],
            check=True,
        )

        handler = functools.partial(QuietHandler, directory=str(self.root / "mirror"))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.mirror = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def test_fetcher_discovers_versioned_channel_and_replaces_bad_cache(self):
        destination = self.root / "download" / PACKAGE
        destination.parent.mkdir()
        destination.write_text("failed download", encoding="ascii")

        result = subprocess.run(
            ["bash", str(FETCHER), PACKAGE, str(destination)],
            env={**os.environ, "MIRROR": self.mirror},
            check=True,
            capture_output=True,
            text=True,
        )

        self.assertIn("from jupiter-3.8.1x", result.stdout)
        subprocess.run(
            ["tar", "--zstd", "-tf", str(destination)],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    def test_fetcher_returns_three_when_package_is_absent(self):
        destination = self.root / "download" / "missing.pkg.tar.zst"

        result = subprocess.run(
            ["bash", str(FETCHER), destination.name, str(destination)],
            env={
                **os.environ,
                "MIRROR": self.mirror,
                "HDR_REPOS": "jupiter-main jupiter-3.8.1x",
            },
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 3)
        self.assertIn("Could not find", result.stderr)
        self.assertFalse(destination.exists())

    def test_fetcher_does_not_report_server_errors_as_absent(self):
        destination = self.root / "download" / "missing.pkg.tar.zst"

        result = subprocess.run(
            ["bash", str(FETCHER), destination.name, str(destination)],
            env={**os.environ, "MIRROR": self.mirror, "HDR_REPOS": "jupiter-broken"},
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("Could not reliably retrieve", result.stderr)

    def test_fetcher_does_not_report_invalid_repositories_as_absent(self):
        destination = self.root / "download" / "missing.pkg.tar.zst"

        result = subprocess.run(
            ["bash", str(FETCHER), destination.name, str(destination)],
            env={**os.environ, "MIRROR": self.mirror, "HDR_REPOS": "not-a-jupiter-repo"},
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid-repository", result.stderr)

    def publish_build(self, repo, builddate):
        package_dir = self.root / "mirror" / repo / "os/x86_64"
        package_dir.mkdir(parents=True, exist_ok=True)
        payload = self.root / f"payload-{repo}-{builddate}"
        (payload / "usr").mkdir(parents=True)
        (payload / ".PKGINFO").write_text(
            f"pkgbase = linux-neptune-616\nbuilddate = {builddate}\n", encoding="ascii"
        )
        subprocess.run(
            ["tar", "--zstd", "-cf", str(package_dir / PACKAGE), "-C", str(payload), ".PKGINFO", "usr"],
            check=True,
        )
        return package_dir / PACKAGE

    def install_kernel(self, builddate):
        # Python 3.8 (CI's Decky runtime) has no str.removeprefix.
        version = PACKAGE[len("linux-neptune-616-headers-") : -len("-x86_64.pkg.tar.zst")]
        desc = self.root / "pacmandb/local" / f"linux-neptune-616-{version}" / "desc"
        desc.parent.mkdir(parents=True)
        desc.write_text(
            f"%NAME%\nlinux-neptune-616\n\n%VERSION%\n{version}\n\n"
            f"%BASE%\nlinux-neptune-616\n\n%BUILDDATE%\n{builddate}\n\n",
            encoding="ascii",
        )
        return self.root / "pacmandb"

    def run_build_matched_fetch(self, destination, **env):
        return subprocess.run(
            ["bash", str(FETCHER), PACKAGE, str(destination)],
            env={
                **os.environ,
                "MIRROR": self.mirror,
                "PACMAN_DBPATH": str(self.install_kernel(200)),
                "STEAMOS_HOST_REPOS": "",
                **env,
            },
            capture_output=True,
            text=True,
        )

    def test_fetcher_skips_same_named_build_that_differs_from_installed_kernel(self):
        self.publish_build("jupiter-main", 100)
        self.publish_build("jupiter-3.9", 200)
        destination = self.root / "download" / PACKAGE

        result = self.run_build_matched_fetch(destination)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("jupiter-main carries a different build", result.stderr)
        self.assertIn("from jupiter-3.9", result.stdout)
        pkginfo = subprocess.run(
            ["tar", "--zstd", "-xOf", str(destination), ".PKGINFO"],
            check=True, capture_output=True, text=True,
        ).stdout
        self.assertIn("builddate = 200", pkginfo)

    def test_fetcher_probes_host_channel_before_jupiter_main(self):
        self.publish_build("jupiter-main", 100)
        self.publish_build("jupiter-3.9", 200)
        destination = self.root / "download" / PACKAGE

        result = self.run_build_matched_fetch(destination, STEAMOS_HOST_REPOS="jupiter-3.9")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("from jupiter-3.9", result.stdout)
        self.assertNotIn("from jupiter-main", result.stdout)

    def test_fetcher_replaces_cached_package_from_a_different_build(self):
        wrong = self.publish_build("jupiter-main", 100)
        self.publish_build("jupiter-3.9", 200)
        destination = self.root / "download" / PACKAGE
        destination.parent.mkdir()
        shutil.copy2(wrong, destination)

        result = self.run_build_matched_fetch(destination, STEAMOS_HOST_REPOS="jupiter-3.9")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("is a different build than the installed kernel", result.stderr)
        self.assertNotIn("Already downloaded", result.stdout)
        pkginfo = subprocess.run(
            ["tar", "--zstd", "-xOf", str(destination), ".PKGINFO"],
            check=True, capture_output=True, text=True,
        ).stdout
        self.assertIn("builddate = 200", pkginfo)

    def test_fetcher_reuses_cached_package_from_the_installed_build(self):
        right = self.publish_build("jupiter-3.9", 200)
        destination = self.root / "download" / PACKAGE
        destination.parent.mkdir()
        shutil.copy2(right, destination)

        result = self.run_build_matched_fetch(destination, MIRROR="http://127.0.0.1:9")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Already downloaded", result.stdout)

    def test_fetcher_returns_three_when_only_other_builds_are_published(self):
        self.publish_build("jupiter-main", 100)
        destination = self.root / "download" / PACKAGE

        result = self.run_build_matched_fetch(destination)

        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("matching the installed kernel (builddate 200)", result.stderr)
        self.assertFalse(destination.exists())

    def test_source_fetcher_reports_mismatched_cache_ownership_before_git(self):
        tree = self.root / "foreign-kernel-tree"
        tree.mkdir()
        fake_bin = self.root / "fake-bin"
        fake_bin.mkdir()
        fake_stat = fake_bin / "stat"
        fake_stat.write_text("#!/bin/sh\nprintf '99999\\n'\n", encoding="ascii")
        fake_stat.chmod(0o755)

        result = subprocess.run(
            ["bash", str(SOURCE_FETCHER), str(tree)],
            env={
                **os.environ,
                "KERNEL_RELEASE": RELEASE,
                "PATH": f"{fake_bin}:{os.environ['PATH']}",
            },
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("is not owned by", result.stderr)
        self.assertNotIn("falling back to a full fetch", result.stdout)

    def test_wifi_target_uses_discovered_channel_and_checks_release(self):
        driver = self.root / "driver"
        driver.mkdir()
        shutil.copy2(WIFI_MAKEFILE, driver / "Makefile")
        pkgbase = self.root / "pkgbase"
        pkgbase.write_text("linux-neptune-616\n", encoding="ascii")

        subprocess.run(
            [
                "make",
                "-C",
                str(driver),
                "steamos-headers",
                f"UNAME_R={RELEASE}",
                f"PKGBASE_FILE={pkgbase}",
                f"STEAMOS_HEADER_FETCHER={FETCHER}",
                f"STEAMOS_MIRROR={self.mirror}",
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        release_file = (
            driver
            / "steamos-headers/usr/lib/modules"
            / RELEASE
            / "build/include/config/kernel.release"
        )
        self.assertEqual(release_file.read_text(encoding="ascii").strip(), RELEASE)

    def test_wifi_target_falls_back_to_prepared_source_tree(self):
        driver = self.root / "driver-fallback"
        driver.mkdir()
        shutil.copy2(WIFI_MAKEFILE, driver / "Makefile")
        pkgbase = self.root / "pkgbase-fallback"
        pkgbase.write_text("linux-neptune-616\n", encoding="ascii")
        tree = self.root / "kernel-tree"
        preparer = self.root / "prepare-kernel.sh"
        preparer.write_text(
            "#!/bin/bash\n"
            "set -eu\n"
            "[ \"$1\" = --wifi ]\n"
            "shift\n"
            "mkdir -p \"$1/include/config\"\n"
            f"printf '%s\\n' '{RELEASE}' > \"$1/include/config/kernel.release\"\n",
            encoding="ascii",
        )

        subprocess.run(
            [
                "make",
                "-C",
                str(driver),
                "steamos-headers",
                f"UNAME_R={RELEASE}",
                f"PKGBASE_FILE={pkgbase}",
                f"STEAMOS_HEADER_FETCHER={FETCHER}",
                f"STEAMOS_MIRROR={self.mirror}",
                "STEAMOS_HEADER_REPOS=jupiter-main",
                f"STEAMOS_KERNEL_PREPARER={preparer}",
                f"STEAMOS_KERNEL_TREE={tree}",
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        build = driver / "steamos-headers/usr/lib/modules" / RELEASE / "build"
        self.assertTrue(build.is_symlink())
        self.assertEqual(build.resolve(), tree.resolve())

    def run_wifi_module_build(self, config, with_symvers=False):
        driver = self.root / f"driver-modules-{len(list(self.root.iterdir()))}"
        driver.mkdir()
        shutil.copy2(WIFI_MAKEFILE, driver / "Makefile")
        kernel = self.root / f"kernel-modules-{len(list(self.root.iterdir()))}"
        (kernel / "include/config").mkdir(parents=True)
        (kernel / ".config").write_text(config + "\n", encoding="ascii")
        (kernel / "include/config/kernel.release").write_text(
            RELEASE + "\n", encoding="ascii"
        )
        record = self.root / f"modpost-warn-{len(list(self.root.iterdir()))}"
        # Stand-in for Kbuild: emit each module as an ELF object with debug info.
        module_object = self.root / "module-with-debug.o"
        if not module_object.exists():
            subprocess.run(
                ["gcc", "-g", "-c", "-x", "c", "-", "-o", str(module_object)],
                input="int aic8800_test_symbol(void) { return 0; }\n",
                text=True, check=True,
            )
        emit = "".join(
            f"\t@mkdir -p $(M)/{name} && cp '{module_object}' $(M)/{name}/{name}.ko\n"
            for name in WIFI_MODULES
        )
        (kernel / "Makefile").write_text(
            "modules:\n"
            f"\t@printf '%s' \"$(KBUILD_MODPOST_WARN)\" > '{record}'\n" + emit,
            encoding="ascii",
        )
        if with_symvers:
            (kernel / "Module.symvers").write_text(
                "0x00000000\\ttest_symbol\\tvmlinux\\tEXPORT_SYMBOL\\t\n",
                encoding="ascii",
            )

        result = subprocess.run(
            [
                "make",
                "-C",
                str(driver),
                "modules",
                f"KDIR={kernel}",
                f"UNAME_R={RELEASE}",
            ],
            capture_output=True,
            text=True,
        )
        return result, record

    def test_wifi_build_warns_modpost_without_symvers_when_modversions_is_off(self):
        result, record = self.run_wifi_module_build(
            "# CONFIG_MODVERSIONS is not set"
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(record.read_text(encoding="ascii"), "1")
        self.assertIn("validate AIC8800 symbols at load time", result.stdout)

    def test_wifi_build_requires_symvers_when_modversions_is_enabled(self):
        result, record = self.run_wifi_module_build("CONFIG_MODVERSIONS=y")

        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(record.exists())
        self.assertIn("Module.symvers is required", result.stdout)

    def test_wifi_build_stays_strict_when_symvers_exists(self):
        result, record = self.run_wifi_module_build(
            "CONFIG_MODVERSIONS=y", with_symvers=True
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(record.read_text(encoding="ascii"), "")

    def test_wifi_build_strips_debug_info_before_install(self):
        # Unstripped, the modules take ~32 MiB of the nearly full SteamOS rootfs.
        result, _ = self.run_wifi_module_build("CONFIG_MODVERSIONS=y", with_symvers=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        driver = sorted(self.root.glob("driver-modules-*"))[-1]
        for name in WIFI_MODULES:
            sections = subprocess.run(
                ["readelf", "-SW", str(driver / name / f"{name}.ko")],
                capture_output=True, text=True, check=True,
            ).stdout
            self.assertNotIn(".debug_", sections, name)
            self.assertIn(".text", sections, name)
        self.assertIn("strip --strip-debug", WIFI_MAKEFILE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
