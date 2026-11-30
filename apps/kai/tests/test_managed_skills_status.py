from pathlib import Path
import json
import os
import subprocess
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1]

class ManagedSkillsStatus(unittest.TestCase):
    def test_missing_selection_is_not_ready_for_startup_or_upgrade(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([str(APP / "kai/files/kai-skills-classic"), "status"],
                env={**os.environ, "KAI_DATA_DIR": directory}, text=True, capture_output=True)
            self.assertFalse(json.loads(result.stdout)["ready"])
            self.assertNotEqual(result.returncode, 0,
                "missing skills must reject startup and select install instead of upgrade")

    def test_runtime_requires_the_compatible_agent_core(self):
        recipe = (APP / "kai/Makefile").read_text()
        self.assertIn("kai-agent (>=0.0.30-$(if $(CONFIG_USE_APK),r)2)", recipe)

if __name__ == "__main__":
    unittest.main()
