"""Exercise Octop install recipes and lifecycle hooks using the shared harness."""
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("registration_harness", ROOT / "tools/tests/test_app_registration.py")
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
harness.CASES = [("octop/octop", "octop", "40-octop.json")]


class OctopRegistration(unittest.TestCase):
    stages = harness.ApplicationRegistrationTest.stages
    test_fresh_install_has_one_manifest_and_both_entries = harness.ApplicationRegistrationTest.test_fresh_install_has_one_manifest_and_both_entries
    test_metadata_icon_upgrade_changes_desktop_asset_without_runtime_reinstall = harness.ApplicationRegistrationTest.test_metadata_icon_upgrade_changes_desktop_asset_without_runtime_reinstall
    test_upgrade_keeps_own_old_link_and_is_idempotent = harness.ApplicationRegistrationTest.test_upgrade_keeps_own_old_link_and_is_idempotent
    test_upgrade_preserves_custom_files_and_other_owners = harness.ApplicationRegistrationTest.test_upgrade_preserves_custom_files_and_other_owners
    test_uninstall_removes_only_links_still_owned_by_the_package = harness.ApplicationRegistrationTest.test_uninstall_removes_only_links_still_owned_by_the_package
    test_reinstall_restores_missing_compatibility_entry = harness.ApplicationRegistrationTest.test_reinstall_restores_missing_compatibility_entry


class OctopPackaging(unittest.TestCase):
    def test_runtime_policy_matches_verified_registry(self):
        policy = json.loads((ROOT / "apps/octop/octop/files/runtime-policy.json").read_text())
        source = json.loads((ROOT / "docs/evidence/octop-container-20261127/M0/registry.json").read_text())
        for profile in ("lite", "full"):
            for arch, platform in (("x86_64", "amd64"), ("aarch64", "arm64")):
                selected = policy["images"][profile][arch]
                expected = source["profiles"][profile]["platforms"][platform]
                self.assertEqual(selected["reference"], expected["reference"])
                self.assertEqual(selected["config_digest"], expected["config_digest"])

    def test_shell_lua_and_translation_files_parse(self):
        base = ROOT / "apps/octop"
        for path in (base / "app-meta-octop").glob("*.sh"):
            subprocess.run(["sh", "-n", str(path)], check=True)
        for name in ("octop.sh", "octop.init", "octop-runtime.sh"):
            subprocess.run(["sh", "-n", str(base / "octop/files" / name)], check=True)
        for path in (base / "luci-app-octop/luasrc").rglob("*.lua"):
            subprocess.run(["luac", "-p", str(path)], check=True)
        subprocess.run(["msgfmt", "--check", "-o", os.devnull,
                        str(base / "luci-app-octop/po/zh-cn/octop.po")], check=True)

    def test_all_staged_runtime_files_have_expected_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            package = harness.PackageStage("octop/octop", Path(directory))
            for path in ("usr/libexec/istorec/octop.sh", "etc/init.d/octop"):
                self.assertTrue(os.access(package.stage / path, os.X_OK))
            self.assertEqual((package.stage / "etc/config/octop").stat().st_mode & 0o777, 0o600)
            self.assertTrue((package.stage / "usr/share/octop/runtime-policy.json").is_file())
            self.assertFalse((package.stage / "usr/share/coding-agents.d").exists())


if __name__ == "__main__":
    unittest.main()
