import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SLEEP = ROOT / "bc250-sleep.sh"


class SleepTests(unittest.TestCase):
    def test_installer_verifies_source_and_refreshes_shared_acpi(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                ["bash", "-c", r'''
source "$1"
base=$2
export TEST_BASE="$base"
mkdir -p "$base/bc250-sleep-$COMMIT"
cat > "$base/bc250-sleep-$COMMIT/install.sh" <<'SH'
#!/bin/bash
printf '%s\n' "${1:-install}" > "$TEST_BASE/installed"
SH
tar -czf "$base/source.tar.gz" -C "$base" "bc250-sleep-$COMMIT"
require_root() { :; }
cat() {
    if [[ "$1" == /sys/class/dmi/id/board_name ]]; then echo "AMD BC-250"
    else command cat "$@"; fi
}
curl() {
    [[ "${@: -1}" == "https://codeload.github.com/superkeka/bc250-sleep/tar.gz/$COMMIT" ]]
    while (($#)); do
        if [[ "$1" == --output ]]; then cp "$base/source.tar.gz" "$2"; return; fi
        shift
    done
    return 1
}
installed() { [[ -e "$base/installed" ]]; }
refresh_power_acpi() { touch "$base/refreshed"; }
if run_upstream_installer install >/dev/null 2>&1; then exit 1; fi
[[ ! -e "$base/installed" && ! -e "$base/refreshed" ]]
ARCHIVE_SHA256=$(sha256sum "$base/source.tar.gz" | cut -d' ' -f1)
run_upstream_installer install >/dev/null
[[ "$(cat "$base/installed")" == install && -e "$base/refreshed" ]]
''', "_", str(SLEEP), directory],
                text=True,
                capture_output=True,
                env=os.environ.copy(),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_status_distinguishes_uninstalled_partial_and_runtime_readiness(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                ["bash", "-c", r'''
source "$1"
base=$2
SLEEP_DIR="$base/etc"
DROPIN="$base/suspend.conf"
POWEROFF_DROPIN="$base/poweroff.conf"
BOOT_UNIT="$base/boot.service"
UPDATE_UNIT="$base/update.service"
KEEP="$base/keep.conf"
POWER_HEAL_UNIT="$base/power-heal.service"
POWER_HEAL_HELPER="$base/power-heal"
systemctl() { return 0; }
mkdir -p "$SLEEP_DIR"
touch "$SLEEP_DIR/config"
rc=0; output=$(status) || rc=$?
[[ "$rc" == 1 && "$output" == "state: not-installed" ]]
touch "$DROPIN"
rc=0; output=$(status) || rc=$?
[[ "$rc" == 2 && "$output" == "state: incomplete" ]]
touch "$BOOT_UNIT" "$UPDATE_UNIT" "$KEEP"
printf '%s\n' '#!/bin/bash' 'printf "%s\n" "$SLEEP_FIXTURE"' > "$SLEEP_DIR/bc250-sleep"
touch "$SLEEP_DIR/bc250-update"
chmod +x "$SLEEP_DIR/bc250-sleep" "$SLEEP_DIR/bc250-update"
printf '1.2.3\n' > "$SLEEP_DIR/VERSION"
installed
export SLEEP_FIXTURE=$'the Sleep button: s3\npower-off: wake\nS3 sleep: ready, the session goes through it'
output=$(status)
[[ "$output" == *"state: ready"* && "$output" == *"version: 1.2.3"* ]]
touch "$POWER_HEAL_UNIT"
rc=0; output=$(status) || rc=$?
[[ "$rc" == 2 && "$output" == *"older toolkit boot repair"* ]]
printf 'compose_acpi_boot_archive\n' > "$POWER_HEAL_HELPER"
output=$(status)
[[ "$output" == *"state: ready"* ]]
export SLEEP_FIXTURE=$'the Sleep button: s3\npower-off: wake\nS3 sleep: ready, the old way (the session is closed for it)'
rc=0; output=$(status) || rc=$?
[[ "$rc" == 2 && "$output" == *"state: attention"* ]]
export SLEEP_FIXTURE=$'the Sleep button: hibernate\nhibernation: ready, the session and all cores come back'
output=$(status)
[[ "$output" == *"state: ready"* ]]
export SLEEP_FIXTURE=$'the Sleep button: hibernate\nhibernation: off: no disk swap\nS3 sleep: ready, the session goes through it'
rc=0; output=$(status) || rc=$?
[[ "$rc" == 2 && "$output" == *"no disk swap"* && "$output" == *"state: attention"* ]]
''', "_", str(SLEEP), directory],
                text=True,
                capture_output=True,
                env=os.environ.copy(),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
