"""Check core telemetry and optional NVIDIA/AMD GPU isolation."""

import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SampleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.started = self.directory / "started"
        self.drm_dir = self.directory / "drm"
        self.env = dict(os.environ)
        self.env["PATH"] = str(self.directory)
        self.env["FAKE_NVIDIA_STARTED"] = str(self.started)
        # Controlled sysfs root: never accidentally read a real host AMD GPU.
        self.env["GPU_DRM_DIR"] = str(self.drm_dir)

    def fake_nvidia(self, output, status=0, stall=False):
        # Controlled PATH: never accidentally use a real GPU in a unit test.
        timeout_link = self.directory / "timeout"
        if not timeout_link.exists():
            timeout_link.symlink_to("/usr/bin/timeout")
        script = self.directory / "nvidia-smi"
        script.write_text(
            "#!/bin/bash\n"
            + ('trap "" TERM\n: >"$FAKE_NVIDIA_STARTED"\n/bin/sleep 60\n' if stall else "")
            + 'printf "%s\\n" "$FAKE_NVIDIA_OUTPUT"\n'
            + 'exit "$FAKE_NVIDIA_EXIT"\n'
        )
        script.chmod(0o755)
        self.env["FAKE_NVIDIA_OUTPUT"] = output
        self.env["FAKE_NVIDIA_EXIT"] = str(status)

    def fake_drm_card(
        self, card_name, vendor="0x1002", busy=None, vram_used=None, vram_total=None, newline="\n"
    ):
        device = self.drm_dir / card_name / "device"
        device.mkdir(parents=True, exist_ok=True)
        if vendor is not None:
            (device / "vendor").write_text(f"{vendor}{newline}")
        if busy is not None:
            (device / "gpu_busy_percent").write_text(f"{busy}{newline}")
        if vram_used is not None:
            (device / "mem_info_vram_used").write_text(f"{vram_used}{newline}")
        if vram_total is not None:
            (device / "mem_info_vram_total").write_text(f"{vram_total}{newline}")

    def run_script_raw(self, name, *args):
        return subprocess.run(
            ["/bin/bash", str(ROOT / name), *args],
            env=self.env, capture_output=True, text=True, check=True, timeout=6,
        )

    def run_script(self, name, *args):
        return self.run_script_raw(name, *args).stdout.strip().split()

    def check_core(self, fields):
        self.assertEqual(len(fields), 11)
        self.assertTrue(all(token.isdecimal() for token in fields[:6]), fields)
        self.assertGreater(int(fields[2]), 0)
        self.assertEqual(fields[6:9], ["-1", "-1", "0"])
        self.assertEqual(fields[10], "lo")
        return float(fields[9])

    def test_core_without_nvidia(self):
        self.check_core(self.run_script("sample.sh", "lo"))

    def test_missing_interface_uses_no_link_marker(self):
        fields = self.run_script("sample.sh", "missing-interface")
        self.assertEqual(fields[4:6], ["0", "0"])
        self.assertEqual(fields[10:], ["-"])

    def test_numeric_first_gpu(self):
        self.fake_nvidia("12, 317, 6144\n20, 512, 8192")
        self.assertEqual(self.run_script("gpu.sh"), ["12", "317", "6144"])

    def test_unsupported_memory(self):
        self.fake_nvidia("25, [Not Supported], 8192")
        self.assertEqual(self.run_script("gpu.sh"), ["25", "-1", "8192"])

    def test_unavailable_gpu(self):
        self.assertEqual(self.run_script("gpu.sh"), ["-1", "-1", "0"])

    def test_failed_query_does_not_report_partial_reading(self):
        self.fake_nvidia("12, 317, 6144", status=1)
        self.assertEqual(self.run_script("gpu.sh"), ["-1", "-1", "0"])

    def test_amd_single_gpu(self):
        self.fake_drm_card("card0", busy=42, vram_used=512 * 1048576, vram_total=16384 * 1048576)
        result = self.run_script_raw("gpu.sh")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.strip().split(), ["42", "512", "16384"])

    def test_amd_multi_gpu_aggregates_and_ignores_connectors_and_other_vendors(self):
        self.fake_drm_card("card0", vendor="0x8086", busy=99, vram_used=1024 * 1048576, vram_total=2048 * 1048576)
        self.fake_drm_card("card1", busy=8, vram_used=24928 * 1048576, vram_total=32624 * 1048576)
        self.fake_drm_card("card2", busy=65, vram_used=30000 * 1048576, vram_total=32624 * 1048576)
        # Connector entries like card1-DP-1 must be ignored even if they have a device directory.
        self.fake_drm_card("card1-DP-1", busy=100, vram_used=9999 * 1048576, vram_total=9999 * 1048576)
        result = self.run_script_raw("gpu.sh")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.strip().split(), ["65", "54928", "65248"])

    def test_amd_missing_vram_reports_unset_without_stderr(self):
        self.fake_drm_card("card0", vendor="0X1002", busy="08", newline="")
        result = self.run_script_raw("gpu.sh")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.strip().split(), ["8", "-1", "0"])

    def test_amd_partial_vram_across_cards_does_not_mix_totals(self):
        self.fake_drm_card("card0", busy=20, vram_used=1024 * 1048576)
        self.fake_drm_card("card1", busy=50, vram_total=8192 * 1048576)
        result = self.run_script_raw("gpu.sh")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.strip().split(), ["50", "1024", "0"])

    def test_amd_missing_used_counter_suppresses_combined_percentage(self):
        self.fake_drm_card("card0", busy=30, vram_used=100 * 1048576, vram_total=100 * 1048576)
        self.fake_drm_card("card1", busy=10, vram_total=900 * 1048576)
        self.assertEqual(self.run_script("gpu.sh"), ["30", "100", "0"])

    def test_amd_ignores_malformed_sysfs_values(self):
        self.fake_drm_card("card0", busy="garbage$(id)", vram_used="bad", vram_total="bad")
        result = self.run_script_raw("gpu.sh")
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.strip().split(), ["-1", "-1", "0"])

    def test_nvidia_takes_precedence_over_amd_and_falls_back_on_error(self):
        self.fake_drm_card("card0", busy=33, vram_used=1024 * 1048576, vram_total=8192 * 1048576)
        self.fake_nvidia("12, 317, 6144")
        self.assertEqual(self.run_script("gpu.sh"), ["12", "317", "6144"])
        self.fake_nvidia("", status=1)
        self.assertEqual(self.run_script("gpu.sh"), ["33", "1024", "8192"])
        self.fake_nvidia("[N/A], 317, 6144", status=0)
        self.assertEqual(self.run_script("gpu.sh"), ["33", "1024", "8192"])

    def test_core_keeps_sampling_while_gpu_is_stalled(self):
        self.fake_nvidia("", stall=True)
        with subprocess.Popen(
            ["/bin/bash", str(ROOT / "gpu.sh")], env=self.env,
            stdout=subprocess.PIPE, text=True,
        ) as gpu:
            deadline = time.monotonic() + 1
            while not self.started.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(self.started.exists(), "the GPU probe did not start")
            first = self.check_core(self.run_script("sample.sh", "lo"))
            second = self.check_core(self.run_script("sample.sh", "lo"))
            self.assertGreater(second, first)
            self.assertIsNone(gpu.poll(), "core samples should finish before the stalled GPU probe")
            self.assertEqual(gpu.communicate(timeout=5)[0].strip(), "-1 -1 0")
            self.assertEqual(gpu.returncode, 0)


if __name__ == "__main__":
    unittest.main()
