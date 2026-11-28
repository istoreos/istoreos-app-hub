from pathlib import Path
import subprocess
import tempfile
import unittest

INIT = Path(__file__).resolve().parents[1] / 'istoreenhance/files/istoreenhance.init'


class GatewayDNSTests(unittest.TestCase):
    def run_fixture(self, extra='', before=''):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / 'domains'
            manifest.write_text('gateway registry.linkease.net\nloopback registry-relay.linkease.net\n')
            hosts, registered, reloads = [root / name for name in ('hosts', 'registered', 'reloads')]
            script = f"""
                . '{INIT}'
                GATEWAY_DOMAINS_FILE='{manifest}'
                GATEWAY_DNSMASQ_HOSTS='{hosts}'
                gateway_mode=1
                gateway_lan_ip() {{ echo 192.168.9.1; }}
                gateway_hosts_registered() {{ test -e '{registered}'; }}
                register_gateway_hosts() {{ touch '{registered}'; }}
                unregister_gateway_hosts() {{ rm -f '{registered}'; }}
                reload_dnsmasq() {{ echo reload >> '{reloads}'; }}
                logger() {{ :; }}
                {before}
                {extra}
                apply_gateway_dns
            """
            result = subprocess.run(['sh', '-c', script], capture_output=True, text=True)
            content = hosts.read_text() if hosts.exists() else ''
            reload_count = len(reloads.read_text().splitlines()) if reloads.exists() else 0
            return result, content, registered.exists(), reload_count

    def test_enable_is_idempotent_and_never_maps_loopback(self):
        result, content, registered, reloads = self.run_fixture(before='apply_gateway_dns || exit 12')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(content, '192.168.9.1 registry.linkease.net\n')
        self.assertTrue(registered)
        self.assertEqual(reloads, 1)

    def test_atomic_install_failure_is_not_reported_as_success(self):
        result, _, _, _ = self.run_fixture(extra='mv() { return 1; }')
        self.assertNotEqual(result.returncode, 0)

    def test_dns_reload_failure_is_not_reported_as_success(self):
        result, _, _, _ = self.run_fixture(extra='reload_dnsmasq() { return 1; }')
        self.assertNotEqual(result.returncode, 0)

    def test_registration_failure_cleans_generated_file(self):
        result, content, registered, _ = self.run_fixture(extra='register_gateway_hosts() { return 1; }')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(content, '')
        self.assertFalse(registered)


if __name__ == '__main__':
    unittest.main()
