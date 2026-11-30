#!/usr/bin/env python3
"""M0 isolated on-device probe. Only creates/removes its own labelled container."""

import argparse
import json
import re
import shlex
import subprocess
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--arch", choices=("amd64", "arm64"), required=True)
    parser.add_argument("--profile", choices=("lite", "full"), required=True)
    parser.add_argument("--disk", required=True)
    parser.add_argument("--attempt", type=int, choices=range(4), default=0)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--registry", type=Path, default=Path("docs/evidence/octop-container-20261127/M0/registry.json"))
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9.]+", args.host):
        parser.error("Use an IPv4 test host")
    if not re.fullmatch(r"/mnt/[A-Za-z0-9_-]+", args.disk):
        parser.error("Use a dedicated mounted disk")
    lock = json.loads(args.registry.read_text())
    reference = lock["profiles"][args.profile]["platforms"][args.arch]["reference"]
    name = f"octop-m0-{args.profile}-{args.attempt}"
    base = f"{args.disk}/Configs/octop-acceptance-20261127/M0/{args.profile}-{args.attempt}"
    port = 18088 + args.attempt * 2 + (args.profile == "full")
    result = {"host": args.host, "arch": args.arch, "profile": args.profile,
              "attempt": args.attempt, "reference": reference, "base": base, "checks": {}}

    def shell(command, check=True, timeout=60):
        proc = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                               "root@" + args.host, command], text=True,
                              capture_output=True, timeout=timeout)
        if check and proc.returncode:
            raise RuntimeError(f"Remote command failed ({proc.returncode}): " + proc.stderr[-1500:])
        return proc

    def run(argv, **kwargs):
        return shell(shlex.join(argv), **kwargs)

    created = False
    try:
        result["device"] = json.loads(shell("ubus call system board").stdout)
        expected = "x86_64" if args.arch == "amd64" else "aarch64"
        assert run(["uname", "-m"]).stdout.strip() == expected
        result["docker_version"] = run(["docker", "version", "--format", "{{.Server.Version}}"] ).stdout.strip()
        expected_config = lock["profiles"][args.profile]["platforms"][args.arch]["config_digest"]
        inspected = run(["docker", "image", "inspect", reference], check=False)
        if inspected.returncode:
            inspected = run(["docker", "image", "inspect", expected_config])
        image = json.loads(inspected.stdout)[0]
        result["image"] = {key: image[key] for key in ("Id", "Architecture", "Size", "RepoDigests")}
        assert image["Id"] == expected_config
        assert run(["docker", "container", "inspect", name], check=False).returncode != 0
        shell("set -eu; mountpoint -q " + shlex.quote(args.disk)
              + "; test ! -e " + shlex.quote(base)
              + "; umask 077; mkdir -p " + shlex.quote(base + "/data") + " " + shlex.quote(base + "/workspace")
              + "; chown 1000:1000 " + shlex.quote(base + "/data") + " " + shlex.quote(base + "/workspace"))
        command = ["docker", "run", "-d", "--name", name, "--label", "io.istoreos.octop.probe=M0",
                   "--user", "1000:1000", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                   "--init", "--memory", "1024m", "--memory-swap", "1024m", "--pids-limit", "512",
                   "--ulimit", "nofile=65535:65535", "--shm-size", "1g",
                   "--tmpfs", "/tmp:rw,nosuid,nodev,mode=1777,size=256m",
                   "--tmpfs", "/run:rw,nosuid,nodev,uid=1000,gid=1000,size=16m",
                   "--tmpfs", "/data:rw,nosuid,nodev,uid=1000,gid=1000,mode=0700,size=16m",
                   "--env", "HOME=/data", "--env", "OCTOP_HOME=/data/.octop",
                   "--env", "OCTOP_DEFAULT_TIMEZONE=Asia/Shanghai",
                   "--publish", f"127.0.0.1:{port}:8088",
                   "--mount", f"type=bind,src={base}/data,dst=/data/.octop",
                   "--mount", f"type=bind,src={base}/workspace,dst=/workspace", expected_config]
        result["runtime_arguments"] = command[5:]
        started = time.monotonic()
        run(command)
        created = True
        healthy = False
        while time.monotonic() - started < 180:
            state = json.loads(run(["docker", "inspect", name, "--format", "{{json .State}}"] ).stdout)
            if not state["Running"]:
                break
            response = run(["curl", "--noproxy", "*", "-fsS", "--max-time", "3",
                            f"http://127.0.0.1:{port}/api/health"], check=False)
            if response.returncode == 0 and state.get("Health", {}).get("Status") == "healthy":
                healthy = True
                result["checks"]["health"] = json.loads(response.stdout)
                break
            time.sleep(2)
        result["startup_seconds"] = round(time.monotonic() - started, 2)
        result["state"] = state
        if not healthy:
            logs = run(["docker", "logs", "--tail", "80", name], check=False)
            text = logs.stdout + logs.stderr
            # Include only failure locations and classifications, never launch credentials.
            result["failure_lines"] = [line for line in text.splitlines()
                                       if re.search(r"Error:|Permission denied|Read-only file|File \"", line)
                                       and not re.search(r"password|token|secret|credential", line, re.I)][-20:]
            raise RuntimeError("Octop did not reach HTTP health within the startup budget")
        code = '''import importlib.metadata as m,json,os,resource,shutil
from pathlib import Path
import octop,playwright
from octop.infra.agents.workspace.dir import apply_explicit_workspace_dir
cfg={'backend':{'type':'local_shell','root_dir':'/'}}
apply_explicit_workspace_dir(cfg,'/workspace');assert cfg['workspace_dir']=='/workspace'
p=Path('/workspace/probe.txt');p.write_text('octop-m0-persistent\\n')
Path('/data/.octop/probe.txt').write_text('octop-m0-data\\n')
print(json.dumps(dict(version=m.version('octop'),uid=os.getuid(),gid=os.getgid(),nofile=resource.getrlimit(resource.RLIMIT_NOFILE),workspace_config=cfg,chromium=shutil.which('chromium'),bundled=json.loads(Path('/etc/octop/bundled-components.json').read_text()))))'''
        result["checks"]["python"] = json.loads(run(["docker", "exec", name, "python", "-c", code]).stdout)
        assert result["checks"]["python"]["version"] == lock["version"]
        assert result["checks"]["python"]["uid"] == 1000
        assert result["checks"]["python"]["nofile"] == [65535, 65535]
        result["checks"]["cli_version"] = run(["docker", "exec", name, "octop", "--version"]).stdout.strip()
        if args.profile == "full":
            result["checks"]["full_imports"] = run(["docker", "exec", name, "python", "-c",
                "import cv2,fastembed,onnxruntime,pymupdf,rapidocr,mss;import importlib.util;assert importlib.util.find_spec('pynput');print('PASS')"], timeout=90).stdout.strip()
            assert result["checks"]["python"]["chromium"]
            browser = '''from playwright.sync_api import sync_playwright
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
 page=b.new_page();page.set_content('<title>Octop M0</title>');assert page.title()=='Octop M0'
 assert len(page.screenshot())>0;b.close();print('PASS')'''
            result["checks"]["browser"] = run(["docker", "exec", name, "python", "-c", browser], timeout=90).stdout.strip()
            run(["docker", "exec", name, "bash", "/app/src/octop/infra/control/desktop/scripts/linux/v1.0/start.sh"], timeout=40)
            desktop = "from octop.infra.control.desktop.capture import ScreenCapture;c=ScreenCapture(display=':99');f=c.capture_jpeg();assert f and f.width>0 and f.height>0;c.close();print('PASS')"
            result["checks"]["desktop"] = run(["docker", "exec", name, "python", "-c", desktop], timeout=40).stdout.strip()
        result["checks"]["resources"] = run(["docker", "stats", "--no-stream", "--format", "{{json .}}", name]).stdout.strip()
        peak = "from pathlib import Path;import json;paths=['/sys/fs/cgroup/memory.peak','/sys/fs/cgroup/memory/memory.max_usage_in_bytes'];print(json.dumps({p:Path(p).read_text().strip() for p in paths if Path(p).is_file()}))"
        result["checks"]["memory_peak"] = json.loads(run(["docker", "exec", name, "python", "-c", peak]).stdout)
        result["checks"]["persistence"] = shell("test \"$(cat " + shlex.quote(base + "/data/probe.txt")
            + ")\" = octop-m0-data; test \"$(cat " + shlex.quote(base + "/workspace/probe.txt")
            + ")\" = octop-m0-persistent; echo PASS").stdout.strip()
        run(["docker", "rm", "-f", name])
        created = False
        run(command)
        created = True
        persistence = "from pathlib import Path;assert Path('/workspace/probe.txt').read_text()=='octop-m0-persistent\\n';assert Path('/data/.octop/probe.txt').read_text()=='octop-m0-data\\n';print('PASS')"
        result["checks"]["recreate_persistence"] = run(["docker", "exec", name, "python", "-c", persistence]).stdout.strip()
        result["status"] = "PASS"
    except Exception as error:
        result["status"] = "FAIL"
        result["error"] = str(error)
    finally:
        if created:
            label = run(["docker", "inspect", "--format", '{{index .Config.Labels "io.istoreos.octop.probe"}}', name], check=False)
            if label.stdout.strip() == "M0":
                result["cleanup_exit"] = run(["docker", "rm", "-f", name], check=False).returncode
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        print(json.dumps({"status": result["status"], "profile": args.profile,
                          "arch": args.arch, "attempt": args.attempt,
                          "evidence": str(args.output)}, ensure_ascii=False))
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
