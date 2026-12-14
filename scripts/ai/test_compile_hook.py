"""임시 저장소에서 Stop hook을 실행한다. JDK와 Gradle 실행은 모의 처리한다."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


HOOK = Path(__file__).resolve().parents[2] / ".agents/hooks/verify_compile.py"
spec = importlib.util.spec_from_file_location("verify_compile", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


class CompileHookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.source = Path("apps/order-service/주문.java")
        self.source.parent.mkdir(parents=True)
        self.source.write_text("before")
        self.git("init", "-q")
        self.git("add", ".")
        self.snapshot()
        self.marker = Path(".git/ai-verify-unresolved")
        self.builds = []

    def git(self, *args):
        subprocess.run(["git", *args], capture_output=True, check=True)

    def snapshot(self):
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                 "commit", "-qam", "fixture")

    def stop(self, result=0, java=True, **payload):
        run = subprocess.run

        def fake_run(args, **kwargs):
            if args[0] == "git":
                return run(args, **kwargs)
            self.assertEqual(args[0], "./gradlew")
            self.builds.append(args)
            if isinstance(result, Exception):
                raise result
            return subprocess.CompletedProcess(args, result, "", "failure" if result else "")

        out = io.StringIO()
        with patch.object(subprocess, "run", fake_run), patch.object(hook, "java_available", return_value=java), \
                patch("sys.stdin", io.StringIO(json.dumps(payload))), patch.dict(os.environ, CC_SKIP_VERIFY="0"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), self.assertRaises(SystemExit) as ctx:
            hook.main()
        return ctx.exception.code, out.getvalue()

    def testDeletedFileAndEmptyFileHaveDifferentFingerprints(self):
        self.source.unlink()
        self.stop()
        self.assertEqual(len(self.builds), 1)
        self.assertIn(":apps:order-service:compileJava", self.builds[0])
        self.stop()
        self.assertEqual(len(self.builds), 1)
        self.source.touch()
        self.stop()
        self.assertEqual(len(self.builds), 2)

    def testCrossModuleRenameIncludesBothModules(self):
        target = Path("infra/gateway/주문.java")
        target.parent.mkdir(parents=True)
        self.git("mv", str(self.source), str(target))
        self.stop()
        self.assertEqual(len(self.builds), 1)
        self.assertIn(":apps:order-service:compileTestJava", self.builds[0])
        self.assertIn(":infra:gateway:compileTestJava", self.builds[0])

    def testRepeatedFailureBlocksPrUntilCleanCheckoutRecheck(self):
        self.source.write_text("broken")
        self.assertEqual(self.stop(result=1)[0], 2)
        self.assertEqual(self.stop(result=1, stop_hook_active=True)[0], 0)
        self.assertTrue(self.marker.exists())
        self.snapshot()
        self.assertEqual(self.stop()[0], 0)
        self.assertEqual(len(self.builds), 3)
        self.assertIn(":apps:order-service:compileJava", self.builds[-1])
        self.assertFalse(self.marker.exists())

    def testAntigravityStopsRetryingButKeepsFailure(self):
        self.source.write_text("broken")
        _, out = self.stop(result=1, hookEventName="Stop")
        self.assertEqual(json.loads(out)["decision"], "continue")
        _, out = self.stop(result=1, hookEventName="Stop", continuationActive=True)
        self.assertEqual(json.loads(out)["decision"], "allow")
        self.assertTrue(self.marker.exists())

    def testUnavailableChecksCannotReuseOldSuccess(self):
        self.source.write_text("valid")
        self.stop()
        self.source.write_text("changed")
        self.stop(java=False)
        self.assertTrue(self.marker.exists())
        self.source.write_text("valid")
        self.stop(result=subprocess.TimeoutExpired("./gradlew", 540))
        self.assertEqual(len(self.builds), 2)
        self.assertTrue(self.marker.exists())
        self.stop()
        self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
