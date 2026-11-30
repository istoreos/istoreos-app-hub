import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import unittest
import urllib.request
from pathlib import Path

H = Path(__file__).resolve().parents[3]
HELPER = H / "apps/changeguard/changeguard/files/usr/libexec/changeguard-package"


class Contract(unittest.TestCase):
    def test_runtime_recipes_use_tabs_and_immutable_release(self):
        for name, version, release in [("changeguard", "0.3.6", "1"), ("linkspace", "0.3.3", "4")]:
            recipe = (H / f"apps/{name}/{name}/Makefile").read_text()
            self.assertRegex(recipe, rf"(?m)^PKG_VERSION:={re.escape(version)}$")
            self.assertRegex(recipe, rf"(?m)^PKG_RELEASE:={release}$")
            self.assertIn(f"releases/download/{name}-runtime-v$(PKG_VERSION)/", recipe)
            match = re.search(rf"^define Package/{name}/install\n(.*?)^endef$", recipe, re.M | re.S)
            self.assertIsNotNone(match)
            for line in match.group(1).splitlines():
                if line.strip():
                    self.assertTrue(line.startswith("\t"), line)

    def test_one_product_identity_and_headless_dependencies(self):
        self.assertFalse(list((H / "apps/changeguard").glob("app-meta-*")))
        meta = (H / "apps/kaiplus/app-meta-kaiplus/Makefile").read_text()
        self.assertIn("+kaiplus", meta)
        mapping = re.split(r"\n    \S", (H / "syncapps.yaml").read_text().split("\n    changeguard:\n", 1)[1], maxsplit=1)[0]
        self.assertNotIn("app-meta-", mapping)
        self.assertIn("meta: []", mapping)
        self.assertFalse((H / "apps/optimemachine").exists())
        self.assertIn("+changeguard", (H / "apps/kaiplus/kaiplus/Makefile").read_text())
        self.assertIn("changeguard (>=0.3.6-$(if $(CONFIG_USE_APK),r)1)", (H / "apps/kaiplus/kaiplus/Makefile").read_text())
        self.assertIn("+linkspace", (H / "apps/changeguard/changeguard/Makefile").read_text())
        self.assertIn("linkspace (>=0.3.3-$(if $(CONFIG_USE_APK),r)4)", (H / "apps/changeguard/changeguard/Makefile").read_text())
        self.assertFalse(list((H / "apps/changeguard/changeguard/files").rglob("*plugin.json")))
        for name in ["changeguard", "linkspace"]:
            self.assertNotIn("optimemachine", (H / f"apps/{name}/{name}/Makefile").read_text())
        self.assertNotIn("optimemachine", HELPER.read_text())
        for obsolete in [
            H / "tools/build-optimemachine-candidate.py",
            H / "tools/build-changeguard-candidate.py",
        ]:
            if obsolete.exists():
                self.assertNotIn("optimemachine", obsolete.read_text())

    def test_offline_hooks_preserve_all_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            keep = root / "configuration"
            keep.write_text("unchanged")
            for phase in ["preinst", "postinst", "prerm"]:
                subprocess.run(["sh", str(HELPER), phase], env={**os.environ, "IPKG_INSTROOT": directory}, check=True)
            self.assertEqual(keep.read_text(), "unchanged")
            self.assertEqual(list(root.iterdir()), [keep])

    def test_lifecycle_still_restarts_after_initialization_and_migration_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / "calls"
            binary = root / "changeguard_bin"
            binary.write_text('#!/bin/sh\nprintf "cli %s\\n" "$1" >> "$CG_TEST_LOG"\nexit 71\n')
            binary.chmod(0o755)
            service = root / "service"
            service.write_text('#!/bin/sh\nprintf "service %s\\n" "$1" >> "$CG_TEST_LOG"\n')
            service.chmod(0o755)
            body = HELPER.read_text().replace("/usr/sbin/changeguard_bin", str(binary)).replace("/etc/init.d/changeguard", str(service))
            env = {**os.environ, "IPKG_INSTROOT": "", "CG_TEST_LOG": str(log)}
            subprocess.run(["sh", "-s", "postinst"], input=body, text=True, env=env, check=True, capture_output=True)
            self.assertEqual(log.read_text().splitlines(), ["cli initialize", "cli migrate-control", "service enable", "service restart"])
            self.assertNotIn("sync-backend", HELPER.read_text())
            self.assertNotIn("refresh-runtime", HELPER.read_text())

    def test_package_preinstall_does_not_delegate_to_the_old_helper(self):
        recipe = (H / "apps/changeguard/changeguard/Makefile").read_text()
        preinstall = re.search(r"define Package/changeguard/preinst\n(.*?)\nendef", recipe, re.S).group(1)
        self.assertNotIn("changeguard-package", preinstall)
        self.assertIn("ubus call service delete", preinstall)
        self.assertIn("killall changeguard_bin", preinstall)
        self.assertIn("pidof changeguard_bin", preinstall)
        self.assertIn("sleep 1", preinstall)

    def test_cli_uses_installed_runtime_even_with_unavailable_recovery_locator(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            binary=root/"installed"
            binary.write_text('#!/bin/sh\nprintf "installed %s\\n" "$1"\n')
            binary.chmod(0o755)
            config=root/"config.json"
            config.write_text('{"recoveryConfig":"/unavailable/config.json"}')
            body=HELPER.read_text().replace("/usr/sbin/changeguard_bin",str(binary)).replace("/etc/changeguard/config.json",str(config))
            result=subprocess.run(["sh","-s","run","version"],input=body,text=True,capture_output=True,env={**os.environ,"IPKG_INSTROOT":""})
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(result.stdout,"installed version\n")

    def test_service_stop_is_never_blocked_by_protection_state(self):
        init = (H / "apps/changeguard/changeguard/files/etc/init.d/changeguard").read_text()
        self.assertNotIn('case "$action"', init)
        self.assertNotIn("maintenance-check", init)
        self.assertNotIn("runtime-path", init)
        self.assertNotIn("initialize", init)
        self.assertNotIn("boot-recover", init)
        self.assertNotIn("changeguard-package", init)

    def test_changeguard_and_linkspace_hooks_never_fail_package_transactions(self):
        for name in ["changeguard"]:
            recipe = (H / f"apps/{name}/{name}/Makefile").read_text()
            phases = ["postinst", "prerm"] if name == "changeguard" else ["preinst", "postinst", "prerm"]
            for phase in phases:
                with self.subTest(package=name, phase=phase), tempfile.TemporaryDirectory() as directory:
                    failing = Path(directory) / "changeguard-package"
                    failing.write_text("#!/bin/sh\nprintf '%s\\n' 'simulated helper failure' >&2\nexit 1\n")
                    failing.chmod(0o755)
                    body = re.search(rf"define Package/{name}/{phase}\n(.*?)\nendef", recipe, re.S).group(1)
                    body = body.replace("$${", "${").replace("$$?", "$?")
                    body = body.replace("/usr/libexec/changeguard-package", str(failing))
                    result = subprocess.run(
                        ["sh", "-s"],
                        input=body,
                        text=True,
                        env={**os.environ, "IPKG_INSTROOT": ""},
                        capture_output=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("simulated helper failure", result.stderr)

    def test_linkspace_and_kai_startup_have_no_guard_lifecycle_dependency(self):
        recipe=(H/"apps/linkspace/linkspace/Makefile").read_text()
        self.assertNotIn("changeguard-package",recipe)
        for phase in ["preinst","postinst","prerm"]:
            self.assertNotIn(f"define Package/linkspace/{phase}",recipe)
        init=(H/"apps/kaiplus/kaiplus/files/kaiplus.init").read_text()
        self.assertNotIn("/etc/init.d/changeguard",init)
        self.assertNotIn("pidof changeguard_bin",init)

    def test_kaiplus_starts_when_both_protection_commands_fail(self):
        init = H / "apps/kaiplus/kaiplus/files/kaiplus.init"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = r'''
set -eu
. "$INIT_SCRIPT"
config_load() { :; }
config_foreach() { get_config kaiplus; }
config_get_bool() { enabled=1; }
config_get() {
    case "$1" in
        data_dir) data_dir="$TEST_HOME" ;;
        backup_dir) backup_dir="$TEST_HOME/backup" ;;
        socket_path) socket_path="$TEST_HOME/kaiplus.sock" ;;
    esac
}
logger() { :; }
changeguard() { echo unexpected-changeguard-call >&2; return 1; }
linkspace() { echo unexpected-linkspace-call >&2; return 1; }
pidof() { return 1; }
procd_open_instance() { :; }
procd_set_param() { printf '%s\n' "$*" >> "$PROCD_LOG"; }
procd_append_param() { :; }
procd_close_instance() { echo closed >> "$PROCD_LOG"; }
start_service
'''
            result = subprocess.run(["sh"], input=script, text=True, capture_output=True,
                                    env={**os.environ, "INIT_SCRIPT": str(init),
                                         "TEST_HOME": str(root / "home"), "PROCD_LOG": str(root / "procd.log")})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            log = (root / "procd.log").read_text()
            self.assertIn("command /usr/sbin/kaiplus_bin kaiplus-web\n", log)
            self.assertIn("closed\n", log)
            self.assertTrue((root / "home/state").is_dir())
            self.assertNotIn("linkspace", init.read_text())

    def test_runtime_only_postinst_work_is_best_effort(self):
        for name in ["agentflow", "kaiplus"]:
            recipe = (H / f"apps/{name}/{name}/Makefile").read_text()
            body = re.search(r"define Package/\$\(PKG_NAME\)/postinst\n(.*?)\nendef", recipe, re.S).group(1)
            self.assertNotRegex(body, r"(?:uci|/etc/init\.d/\S+) .*\|\| exit")
            self.assertRegex(body, r"(?m)^exit 0$")

    @unittest.skipUnless(os.environ.get("CG_VERIFY_PUBLIC_RELEASE"), "explicit public release verification required")
    def test_public_assets_match_hashes_and_layout(self):
        for name, version, executable in [("changeguard", "0.3.6", "changeguard_bin"), ("linkspace", "0.3.3", "linkspace")]:
            hashes = (H / f"apps/{name}/{name}/release.mk").read_text()
            for arch in ["x86_64", "aarch64"]:
                expected = re.search(rf"^{name.upper()}_HASH_{arch}:=([0-9a-f]{{64}})$", hashes, re.M).group(1)
                url = f"https://github.com/istoreos/istoreos-app-hub/releases/download/{name}-runtime-v{version}/{name}-{version}-{arch}.tar.gz"
                with urllib.request.urlopen(url, timeout=60) as response:
                    body = response.read()
                self.assertEqual(hashlib.sha256(body).hexdigest(), expected)
                with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as package:
                    names = package.getnames()
                self.assertIn(f"./{name}-{version}/{executable}", names)
                self.assertEqual(f"./{name}-{version}/dependency.json" in names, name == "linkspace")


if __name__ == "__main__":
    unittest.main()
