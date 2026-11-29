"""Exercise sample.sh with a fake nvidia-smi; no GPU hardware required."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SampleTests(unittest.TestCase):
    def run_sample(self, nvidia_output=None, nvidia_exit=0):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            if nvidia_output is not None:
                fake_smi = directory / "nvidia-smi"
                fake_smi.write_text(
                    "#!/usr/bin/env bash\n"
                    'printf "%s\\n" "$FAKE_NVIDIA_OUTPUT"\n'
                    'exit "$FAKE_NVIDIA_EXIT"\n'
                )
                fake_smi.chmod(0o755)
            env = dict(os.environ)
            if nvidia_output is not None:
                env["PATH"] = str(directory) + os.pathsep + env["PATH"]
                env["FAKE_NVIDIA_OUTPUT"] = nvidia_output
                env["FAKE_NVIDIA_EXIT"] = str(nvidia_exit)
            else:
                # Exclude any real nvidia-smi while keeping bash/coreutils reachable
                # only via an empty PATH (sample.sh uses bash builtins otherwise).
                env["PATH"] = str(directory)
            result = subprocess.run(
                ["/bin/bash", str(ROOT / "sample.sh"), "lo"],
                env=env, capture_output=True, text=True, check=True, timeout=5,
            )
            fields = result.stdout.strip().split()
            self.assertEqual(len(fields), 11, f"expected 11 fields, got: {result.stdout!r}")
            return fields

    def test_nvidia_numeric_fields(self):
        fields = self.run_sample("12, 317, 6144")
        self.assertEqual(fields[6:9], ["12", "317", "6144"])

    def test_nvidia_na_memory_does_not_emit_non_numeric_tokens(self):
        fields = self.run_sample("18, [N/A], [N/A]")
        self.assertEqual(fields[6:9], ["18", "-1", "0"])

    def test_nvidia_not_supported_with_spaces_preserves_field_count(self):
        fields = self.run_sample("25, [Not Supported], 8192")
        self.assertEqual(fields[6:9], ["25", "-1", "8192"])

    def test_nvidia_unavailable_reports_minus_one(self):
        fields = self.run_sample(None)
        self.assertEqual(fields[6:9], ["-1", "-1", "0"])

    def test_nvidia_failure_reports_minus_one(self):
        fields = self.run_sample("NVIDIA-SMI has failed", nvidia_exit=1)
        self.assertEqual(fields[6:9], ["-1", "-1", "0"])


if __name__ == "__main__":
    unittest.main()
