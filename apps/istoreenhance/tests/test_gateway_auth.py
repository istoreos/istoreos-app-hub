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
            binary = Path(directory) / 'iStoreEnhance'
            binary.write_text('#!/bin/sh\nprintf \"1\\n\"\n')
            binary.chmod(0o755)
            script = f"""
                . '{INIT}'
                GATEWAY_KEY_FILE='{key}'
                GATEWAY_BINARY='{binary}'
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

    def test_key_generation_works_without_od_on_openwrt(self):
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'key'
            script = f"""
                . '{INIT}'
                GATEWAY_KEY_FILE='{key}'
                gateway_mode=1
                gateway_binary() {{ echo 1; }}
                GATEWAY_BINARY=gateway_binary
                od() {{ return 127; }}
                hexdump() {{ printf '%s' '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef'; }}
                prepare_gateway_auth
            """
            result = subprocess.run(['sh', '-c', script], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertRegex(key.read_text().strip(), r'^[0-9a-f]{64}$')
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)

    def test_old_binary_cannot_enable_gateway(self):
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'key'
            result = subprocess.run(['sh', '-c', f". '{INIT}'; GATEWAY_BINARY=/bin/false; GATEWAY_KEY_FILE='{key}'; gateway_mode=1; prepare_gateway_auth"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(key.exists())

    def test_pairing_preserves_gateway_dns_and_warns_about_public_networks(self):
        init = INIT.read_text()
        self.assertIn('apply_gateway_dns', init)
        self.assertIn('register_gateway_hosts()', init.replace('unregister_gateway_hosts()', ''))
        cbi = (ROOT / 'luci-app-istoreenhance/luasrc/model/cbi/istoreenhance.lua').read_text()
        self.assertIn('trusted home or office LAN', cbi)
        self.assertIn('public Internet', cbi)

    def test_luci_displays_key_without_allowing_weak_password(self):
        cbi = (ROOT / 'luci-app-istoreenhance/luasrc/model/cbi/istoreenhance.lua').read_text()
        self.assertIn('gateway_key', cbi)
        self.assertIn('ks-cli gateway use gateway', cbi)
        self.assertIn('KSPEEDER_GATEWAY_KEY_FILE', INIT.read_text())


class GatewayControlPortGuidanceTests(unittest.TestCase):
    def test_pairing_uses_control_port_in_luci_guidance(self):
        cbi = (ROOT / 'luci-app-istoreenhance/luasrc/model/cbi/istoreenhance.lua').read_text()
        self.assertIn('ROUTER_IP:ADMIN_PORT', cbi)
        self.assertIn('HTTPS port is discovered', cbi)
        self.assertIn('local DNS', cbi)

if __name__ == '__main__':
    unittest.main()
