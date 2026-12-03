"""Check core telemetry and optional GPU isolation with a fake NVIDIA tool."""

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
        self.env = dict(os.environ)
        self.env["PATH"] = str(self.directory)
        self.env["FAKE_NVIDIA_STARTED"] = str(self.started)

    def fake_nvidia(self, output, status=0, stall=False):
        # Controlled PATH: never accidentally use a real GPU in a unit test.
        (self.directory / "timeout").symlink_to("/usr/bin/timeout")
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

    def run_script(self, name, *args):
        return subprocess.run(
            ["/bin/bash", str(ROOT / name), *args],
            env=self.env, capture_output=True, text=True, check=True, timeout=6,
        ).stdout.strip().split()

    def check_core(self, fields):
        self.assertEqual(len(fields), 11)
        self.assertTrue(all(token.isdecimal() for token in fields[:6]), fields)
        self.assertGreater(int(fields[2]), 0)
        self.assertEqual(fields[6:9], ["-1", "-1", "0"])
        self.assertEqual(fields[10], "lo")
        return float(fields[9])

    def test_core_without_nvidia(self):
        self.check_core(self.run_script("sample.sh", "lo"))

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
