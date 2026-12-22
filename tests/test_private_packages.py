import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CALLERS = (
    ROOT / "bc250-power.sh",
    ROOT / "bc250-40cu.sh",
    ROOT / "video-codec/bc250-video-codec.sh",
)
BLOCK = re.compile(
    r"^# >>> private_signed_packages.*?^# <<< private_signed_packages$",
    re.M | re.S,
)

PACMAN = r"""#!/bin/bash
printf '%s\n' "$*" >> "$LOG"
db=
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
    [[ ${args[i]} == --dbpath ]] && db=${args[i+1]}
done
if [[ " $* " != *" -Sy "* ]]; then
    for arg in "$@"; do
        [[ " ${MISSING:-} " == *" $arg "* ]] \
            && { echo "error: target not found: $arg" >&2; exit 1; }
    done
fi
case " $* " in
    *" -Sy "*) mkdir -p "$db/sync" ;;
    *" -Sw "*) exit "${SW_STATUS:-0}" ;;
    *"%f"*)
        for arg in "$@"; do
            case $arg in -*|"$db"|%f) ;; *) echo "$arg-1-1-x86_64.pkg.tar.zst" ;; esac
        done ;;
    *"%n"*)
        echo libdep
        for arg in "$@"; do
            case $arg in -*|"$db"|%n) ;; *) echo "$arg" ;; esac
        done ;;
    *) exit 64 ;;
esac
"""


class PrivateSignedPackagesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        (self.root / "sysdb/local").mkdir(parents=True)
        self.log = self.root / "pacman.log"
        self.tool("pacman", PACMAN)
        self.tool("pacman-key", "#!/bin/sh\nexit 0\n")
        self.tool(
            "pacman-conf",
            "#!/bin/sh\n"
            f"case \"$1\" in DBPath) echo '{self.root}/sysdb/' ;; "
            f"CacheDir) echo '{self.cache}/' ;; esac\n",
        )
        # CI runners keep the temp dir on the root filesystem, which the helper
        # rightly refuses; report a distinct device for "/" unless a test
        # simulates the rootfs itself.
        self.tool(
            "stat",
            "#!/bin/sh\n"
            'for arg do last=$arg; done\n'
            '[ "$last" = / ] && { echo 4294967295; exit 0; }\n'
            f"exec {shutil.which('stat')} \"$@\"\n",
        )
        for name in ("libdep", "cmake", "clang", "clang-libs", "lld"):
            self.package(name)
        self.target = self.root / "private"
        self.target.mkdir(mode=0o700)

    def tearDown(self):
        self.temp.cleanup()

    def tool(self, name, body):
        path = self.bin / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)

    def package(self, name):
        work = self.root / "pkgwork" / name
        (work / "usr/bin").mkdir(parents=True)
        (work / "usr/bin" / name).write_text("#!/bin/sh\n", encoding="utf-8")
        (work / ".PKGINFO").write_text(f"pkgname = {name}\n", encoding="utf-8")
        subprocess.run(
            ["bsdtar", "--zstd", "-cf", str(self.cache / f"{name}-1-1-x86_64.pkg.tar.zst"),
             "-C", str(work), ".PKGINFO", "usr"],
            check=True,
        )

    def run_helper(self, *args, script=CALLERS[0], **env):
        block = BLOCK.search(script.read_text(encoding="utf-8")).group(0)
        program = (
            "set -euo pipefail\n"
            'log() { echo "log: $*"; }\n'
            'die() { echo "die: $*" >&2; exit 1; }\n'
            f"{block}\n"
            'private_signed_packages "$@"\n'
        )
        return subprocess.run(
            ["bash", "-c", program, "helper", *args],
            env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}",
                 "LOG": str(self.log), **env},
            capture_output=True, text=True,
        )

    def calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def test_helper_is_identical_in_every_staged_script(self):
        blocks = {path.name: BLOCK.search(path.read_text(encoding="utf-8")).group(0)
                  for path in CALLERS}
        self.assertEqual(len(set(blocks.values())), 1, list(blocks))

    def test_unpacks_signed_packages_without_touching_the_system_database(self):
        result = self.run_helper(str(self.target), "--deps", "cmake")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / "usr/bin/cmake").exists())
        self.assertTrue((self.target / "usr/bin/libdep").exists())
        self.assertFalse((self.target / ".PKGINFO").exists())
        self.assertFalse((self.target / ".pacman-db").exists())
        private_db = f"--dbpath {self.target}/.pacman-db"
        operations = []
        for call in self.calls():
            self.assertIn(private_db, call)
            operations.append(re.search(r"(?<!-)-S[a-z]*", call).group(0))
        self.assertEqual(operations, ["-Sy", "-Sp", "-Sw", "-Sp"])
        download = next(call for call in self.calls() if " -Sw " in call)
        self.assertIn("--nodeps --nodeps libdep cmake", download)

    def test_without_deps_only_the_named_packages_are_used(self):
        result = self.run_helper(str(self.target), "clang", "lld")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.target / "usr/bin/libdep").exists())
        download = next(call for call in self.calls() if " -Sw " in call)
        self.assertTrue(download.endswith("--nodeps --nodeps clang lld"))

    def test_optional_package_is_used_when_the_channel_provides_it(self):
        result = self.run_helper(str(self.target), "clang", "clang-libs?", "lld")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / "usr/bin/clang-libs").exists())
        download = next(call for call in self.calls() if " -Sw " in call)
        self.assertTrue(download.endswith("--nodeps --nodeps clang clang-libs lld"))

    def test_optional_package_is_skipped_on_pre_split_channels(self):
        # extra-3.9 (LLVM 22) ships libclang inside clang; there is no clang-libs.
        result = self.run_helper(str(self.target), "clang", "clang-libs?", "lld",
                                 MISSING="clang-libs")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / "usr/bin/clang").exists())
        self.assertFalse((self.target / "usr/bin/clang-libs").exists())
        download = next(call for call in self.calls() if " -Sw " in call)
        self.assertTrue(download.endswith("--nodeps --nodeps clang lld"))

    def test_missing_required_package_is_still_fatal(self):
        result = self.run_helper(str(self.target), "clang", "lld", MISSING="lld")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Could not download and verify", result.stderr)

    def test_refuses_the_root_filesystem(self):
        self.tool("stat", "#!/bin/sh\necho 42\n")
        result = self.run_helper(str(self.target), "clang")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nearly full root filesystem", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_refuses_a_symlinked_directory(self):
        link = self.root / "link"
        link.symlink_to(self.target)
        result = self.run_helper(str(link), "clang")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_download_or_verification_failure_is_fatal(self):
        result = self.run_helper(str(self.target), "clang", SW_STATUS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Could not download and verify", result.stderr)
        self.assertFalse((self.target / "usr").exists())

    def test_archive_missing_from_the_cache_is_fatal(self):
        (self.cache / "lld-1-1-x86_64.pkg.tar.zst").unlink()
        result = self.run_helper(str(self.target), "lld")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing from the cache", result.stderr)


class RootfsPackageGuardTests(unittest.TestCase):
    """Large build-only tools must never be pacman-installed into the rootfs."""

    @staticmethod
    def pacman_installs(path):
        text = path.read_text(encoding="utf-8").replace("\\\n", " ")
        return [line for line in text.splitlines()
                if re.search(r"^\s*pacman\s+-S(?!p|w)", line)]

    LARGE = ("clang", "clang-libs", "lld", "llvm", "llvm-libs",
             "cmake", "vulkan-headers", "rust")

    def assert_no_large_tool(self, path, line):
        for package in self.LARGE:
            self.assertNotRegex(line, rf"(?<![\w-]){re.escape(package)}(?![\w-])",
                                f"{path.name}: {line.strip()}")

    def test_large_build_tools_are_not_installed_with_pacman(self):
        for path in CALLERS:
            lines = self.pacman_installs(path)
            self.assertTrue(lines, path.name)
            for line in lines:
                self.assert_no_large_tool(path, line)

    def test_package_arrays_handed_to_pacman_exclude_large_build_tools(self):
        for path in CALLERS:
            text = path.read_text(encoding="utf-8")
            for body in re.findall(r"(?ms)^[\w-]+\(\) \{\n.*?^\}$", text):
                if not re.search(r'pacman\s+-S\w*\s[^\n]*"\$\{packages\[@\]\}"', body):
                    continue
                for line in re.findall(r"(?m)^.*packages(?:\+?=)\(.*$", body):
                    self.assert_no_large_tool(path, line)

    def test_core_unlock_uses_private_llvm_when_missing(self):
        power = CALLERS[0].read_text(encoding="utf-8")
        self.assertIn('private_signed_packages "$llvm_dir" clang \'clang-libs?\' lld llvm-libs', power)
        self.assertIn("core_unlock_clang -I", power)
        self.assertNotRegex(power, r"(?m)^\s*clang -I")

    def test_umr_uses_private_cmake_when_missing(self):
        umr = CALLERS[1].read_text(encoding="utf-8")
        self.assertIn('private_signed_packages "$PRIVATE_TOOLS_DIR" --deps cmake', umr)
        self.assertNotRegex(umr, r"(?m)^\s*cmake (-S|--build|--install)")


if __name__ == "__main__":
    unittest.main()
