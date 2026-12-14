"""스택 준비 실패를 실행 실패와 구분한다. Docker를 실행하지 않는다."""
from pathlib import Path
import subprocess
import tempfile
import unittest


class StackArgumentTest(unittest.TestCase):
    def test_invalidTimeoutIsPreflightFailure(self):
        script = Path(__file__).resolve().with_name("stack-up.sh")
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", root], check=True)
            for args in ([], ["0"], ["-2"], ["abc"]):
                with self.subTest(args=args):
                    proc = subprocess.run(["bash", str(script), "--timeout", *args], cwd=root,
                                          capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn("--timeout", proc.stderr)


if __name__ == "__main__":
    unittest.main()
