"""Test the CLI's observable read-only and failure behavior without a daemon."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNTIME = Path(__file__).resolve().parents[1] / "octop/files/octop-runtime.sh"


class RuntimeReadOnly(unittest.TestCase):
    def invoke(self, action, mode):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake = root / "docker"
            fake.write_text(f"#!{sys.executable}\n" + '''import os,sys,json
from pathlib import Path
args=sys.argv[1:]
with Path(os.environ['TRACE']).open('a') as out:out.write(json.dumps(args)+'\\n')
mode=os.environ['MODE']
if args[0]=='info':
 if mode=='empty-success':print('Cannot connect to daemon',file=sys.stderr);sys.exit(0)
 if mode=='failure':sys.exit(1)
 print('27.3.1');sys.exit(0)
if args[:2]==['container','inspect']:
 if mode=='foreign':sys.exit(0)
 if mode=='uncertain':print('Cannot connect to daemon',file=sys.stderr);sys.exit(1)
 print('Error: No such container: octop',file=sys.stderr);sys.exit(1)
if args[0]=='inspect' and mode=='foreign':print('other-app');sys.exit(0)
sys.exit(2)
''')
            fake.chmod(0o755)
            trace = root / "trace"
            result = subprocess.run(["sh", str(RUNTIME), action], text=True, capture_output=True,
                                    env={**os.environ, "PATH": str(root) + ":" + os.environ["PATH"],
                                         "MODE": mode, "TRACE": str(trace)})
            return result, trace.read_text() if trace.exists() else ""

    def test_empty_successful_docker_info_is_not_a_live_daemon(self):
        result, trace = self.invoke("status", "empty-success")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("inspect", trace)

    def test_daemon_failure_does_not_report_uninstalled(self):
        result, _ = self.invoke("status", "failure")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("uninstalled", result.stdout)

    def test_missing_container_is_reported_without_mutation(self):
        result, trace = self.invoke("status", "available")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "uninstalled\n")
        self.assertNotIn("run", trace)
        self.assertNotIn("pull", trace)

    def test_foreign_container_is_rejected(self):
        result, trace = self.invoke("status", "foreign")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn('"rm"', trace)

    def test_failed_inspection_is_not_treated_as_a_missing_container(self):
        result, trace = self.invoke("status", "uncertain")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("uninstalled", result.stdout)
        self.assertNotIn('"rm"', trace)

    def test_unknown_action_never_invokes_docker(self):
        result, trace = self.invoke("restart;printf invalid", "available")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(trace, "")


if __name__ == "__main__":
    unittest.main()
