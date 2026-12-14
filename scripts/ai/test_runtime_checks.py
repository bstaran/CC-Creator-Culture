"""실제 Docker와 k6를 실행하지 않고 성능 비교와 스택 검증의 종료 코드를 확인한다."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SCENARIO = "scenarios/sample.js"


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("perf", HERE / "perf-compare.py")
        self.perf = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.perf)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.perf.ROOT = temp.name
        self.perf.CACHE = str(self.root / "cache")
        self.baseline = Path(self.perf.baseline_path(SCENARIO))
        script = self.root / "load-test" / SCENARIO
        script.parent.mkdir(parents=True)
        script.touch()
        self.metrics = {"http_req_duration": {"p(95)": 100, "med": 60},
                        "http_req_failed": {"value": 0}, "http_reqs": {"rate": 10, "count": 20}}
        self.exit_code = 0
        self.calls = []

    def fake_run(self, cmd, **kwargs):
        if cmd[0] == "git":
            return subprocess.CompletedProcess(cmd, 0, "abcd123\n", "")
        self.assertEqual(cmd[0], "docker")
        self.calls.append(cmd)
        target = Path(cmd[cmd.index("--summary-export") + 1]).name
        (self.root / "load-test" / target).write_text(json.dumps({"metrics": self.metrics}))
        return subprocess.CompletedProcess(cmd, self.exit_code, "", "")

    def run_cli(self, action="baseline", scenario=SCENARIO, runs=1):
        args = ["perf-compare.py", action, scenario, "--runs", str(runs)]
        with patch("sys.argv", args), patch("subprocess.run", self.fake_run), patch("time.sleep"), \
                patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()):
            return self.perf.main()

    def test_localEndpointsOverrideExternalSettings(self):
        with patch.dict(os.environ, BASE_URL="https://example.invalid"):
            self.assertEqual(self.run_cli(), 0)
        for setting in ("TARGET=local", "BASE_URL=http://gateway:8080",
                        "SMOKE_URL=http://gateway:8080/api/v1/products", "EMBED_URL=http://embedding-service:8000/embed"):
            self.assertIn(setting, self.calls[0])

    def test_onlyLocalScenarioFilesAreAccepted(self):
        (self.root / "outside.js").touch()
        self.assertEqual(self.run_cli(scenario="../outside.js"), 2)
        self.assertFalse(self.calls)

    def test_invalidSampleDoesNotOverwriteBaseline(self):
        self.assertEqual(self.run_cli(), 0)
        original = self.baseline.read_bytes()
        for field, key, value in (("http_req_duration", "p(95)", None), ("http_req_duration", "p(95)", 0),
                                  ("http_req_failed", "value", float("nan")), ("http_req_failed", "value", 1.1),
                                  ("http_reqs", "count", 0), ("http_reqs", "rate", 0)):
            with self.subTest(key=key, value=value), patch.dict(self.metrics[field], {key: value}):
                self.assertEqual(self.run_cli(), 2)
                self.assertEqual(self.baseline.read_bytes(), original)

    def test_missingMetricsCannotPassComparison(self):
        self.assertEqual(self.run_cli(), 0)
        self.metrics = {}
        self.assertEqual(self.run_cli("compare"), 2)

    def test_badBaselineStopsBeforeMeasurement(self):
        self.assertEqual(self.run_cli(), 0)
        self.calls.clear()
        data = json.loads(self.baseline.read_text())
        data["median"]["p95_ms"] = None
        self.baseline.write_text(json.dumps(data))
        self.assertEqual(self.run_cli("compare"), 2)
        self.assertFalse(self.calls)

    def test_nonzeroK6ExitWithSummaryIsNotSuccess(self):
        self.exit_code = 1
        self.assertEqual(self.run_cli(), 2)
        self.assertFalse(self.baseline.exists())

    def test_noRunsIsNotABaseline(self):
        self.assertEqual(self.run_cli(runs=0), 2)

    def test_regressionAndValidComparisonAreDistinct(self):
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.run_cli("compare"), 0)
        self.metrics["http_req_duration"]["p(95)"] = 111
        self.assertEqual(self.run_cli("compare"), 1)


class StackTest(unittest.TestCase):
    def test_smokePreservesFirstFailureAndCleansUp(self):
        self.assertTrue((HERE / "stack-smoke.sh").is_file())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copy(HERE / "stack-smoke.sh", root)
            for up, smoke, down, expected in ((0, 0, 0, 0), (0, 7, 0, 7), (3, 0, 4, 3), (0, 0, 4, 4)):
                with self.subTest(up=up, smoke=smoke, down=down):
                    for name, code in (("stack-up", up), ("smoke-gateway", smoke), ("stack-down", down)):
                        script = root / (name + ".sh")
                        script.write_text(f"#!/bin/sh\necho {name}\nexit {code}\n")
                        script.chmod(0o755)
                    proc = subprocess.run(["bash", "stack-smoke.sh"], cwd=root, capture_output=True, text=True)
                    self.assertEqual(proc.returncode, expected)
                    self.assertEqual(proc.stdout.splitlines(),
                                     ["stack-up"] + ([] if up else ["smoke-gateway"]) + ["stack-down"])

    def test_downPropagatesComposeFailure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, body in (("git", "pwd"), ("docker", "exit 8")):
                (root / name).write_text("#!/bin/sh\n" + body + "\n")
                (root / name).chmod(0o755)
            proc = subprocess.run(["bash", str(HERE / "stack-down.sh")], cwd=root, capture_output=True,
                                  env=dict(os.environ, PATH=f"{root}:/usr/bin:/bin"))
            self.assertEqual(proc.returncode, 8)


if __name__ == "__main__":
    unittest.main()
