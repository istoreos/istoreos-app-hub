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

class GatewayOptionalStartupTests(unittest.TestCase):
    def test_gateway_initialization_failure_keeps_native_service(self):
        for failure in ['auth', 'dns']:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                script = f"""
                    . '{INIT}'
                    GATEWAY_STATUS_FILE='{root}/gateway.status'
                    config_load() {{ :; }}
                    config_foreach() {{ enabled=1; gateway_mode=1; port=5443; adminport=5003; cache='{root}'; }}
                    prepare_gateway_auth() {{ {'return 1' if failure == 'auth' else ':'}; }}
                    apply_gateway_dns() {{ {'return 1' if failure == 'dns' else ':'}; }}
                    remove_gateway_dns() {{ touch '{root}/dns-cleaned'; }}
                    logger() {{ :; }}
                    procd_open_instance() {{ touch '{root}/started'; }}
                    procd_set_param() {{ echo "$*" >> '{root}/procd'; }}
                    procd_append_param() {{ echo "$*" >> '{root}/procd'; }}
                    procd_close_instance() {{ :; }}
                    start_service
                """
                result = subprocess.run(['sh', '-c', script], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue((root/'started').exists(), 'optional gateway stopped native service')
                self.assertTrue((root/'dns-cleaned').exists())
                self.assertEqual((root/'gateway.status').read_text(), 'failed\n')
                self.assertNotIn('KSPEEDER_GATEWAY_KEY_FILE', (root/'procd').read_text())

    def test_shipped_manifest_does_not_publish_retired_relay(self):
        manifest = (ROOT/'istoreenhance/files/gateway-domains.conf').read_text()
        self.assertNotIn('registry-relay', manifest)
        self.assertNotIn('ghcr-relay', manifest)


class GatewayEffectiveStatusTests(unittest.TestCase):
    def test_luci_status_uses_actual_running_gateway_state(self):
        controller = ROOT/'luci-app-istoreenhance/luasrc/controller/istoreenhance.lua'
        for prepared_failed, effective in [(False, False), (False, True), (True, True)]:
            with self.subTest(prepared_failed=prepared_failed, effective=effective):
                # Exercise the actual controller function; stub only OpenWrt IO.
                script = f"""
                    module = function() end
                    package.seeall = function() end
                    local result
                    package.preload['luci.sys'] = function() return {{call=function() return 0 end,exec=function() return '{{"schema_version":1,"enabled":{str(effective).lower()}}}' end}} end
                    package.preload['luci.jsonc'] = function() return {{parse=function() return {{schema_version=1,enabled={str(effective).lower()}}} end}} end
                    package.preload['nixio.fs'] = function() return {{readfile=function() return '{"failed" if prepared_failed else "enabled"}\\n' end}} end
                    package.preload['luci.model.uci'] = function() return {{cursor=function() return {{get_first=function(_,_,_,option) if option=='gateway_mode' then return '1' else return '5003' end end}} end}} end
                    package.preload['luci.dispatcher'] = function() return {{build_url=function() return '' end}} end
                    package.preload['luci.http'] = function() return {{}} end
                    package.preload['luci.model.linkease.apps_openwrt'] = function() return {{new=function() return {{}} end}} end
                    package.preload['luci.model.linkease.apps_compat'] = function() return {{new=function() return {{legacy_status=function(_,_,fields) result=fields end}} end}} end
                    dofile('{controller}')
                    istoreenhance_status()
                    assert(result.gateway_failed == {str(prepared_failed or not effective).lower()}, 'LuCI hid an ineffective gateway')
                """
                result = subprocess.run(['lua','-'],input=script,capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)


if __name__ == '__main__':
    unittest.main()
