import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / 'istoreenhance/files/istoreenhance.init'

class GatewayAuthTests(unittest.TestCase):
    def test_key_generation_is_private_stable_and_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'gateway.key'
            script = f"""
                . '{INIT}'
                GATEWAY_KEY_FILE='{key}'
                gateway_mode=0
                prepare_gateway_auth
                test ! -e '{key}' || exit 10
                gateway_mode=1
                prepare_gateway_auth || exit 11
                cp '{key}' '{key}.old'
                prepare_gateway_auth || exit 12
                cmp '{key}' '{key}.old' || exit 13
            """
            result = subprocess.run(['sh', '-c', script], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertRegex(key.read_text().strip(), r'^[0-9a-f]{64}$')
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)

    def test_luci_displays_key_without_allowing_weak_password(self):
        cbi = (ROOT / 'luci-app-istoreenhance/luasrc/model/cbi/istoreenhance.lua').read_text()
        self.assertIn('gateway_key', cbi)
        self.assertIn('ks-cli gateway use gateway', cbi)
        self.assertIn('KSPEEDER_GATEWAY_KEY_FILE', INIT.read_text())

if __name__ == '__main__':
    unittest.main()
