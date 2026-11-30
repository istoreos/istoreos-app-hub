#!/usr/bin/env python3
"""Restart Docker and the explicitly selected dedicated acceptance device."""
import argparse
import json
import subprocess
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"host": args.host, "checks": {}}

    def ssh(command, check=True, timeout=60):
        proc = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3",
                               "-o", "ServerAliveInterval=3", "-o", "ServerAliveCountMax=1",
                               "root@" + args.host, command], text=True, capture_output=True,
                              timeout=timeout)
        if check and proc.returncode:
            raise RuntimeError("Device command failed: " + command.split()[0])
        return proc

    def wait(command, value, seconds=300):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                p = ssh(command, check=False, timeout=10)
                if p.returncode == 0 and p.stdout.strip() == value:
                    return
            except subprocess.TimeoutExpired:
                pass
            time.sleep(3)
        raise RuntimeError("Restart readiness timed out")

    started = time.monotonic()
    try:
        data = ssh("uci -q get octop.main.data_path").stdout.strip()
        if "/Configs/octop-acceptance-" not in data or not data.endswith("/M2/data"):
            raise RuntimeError("Dedicated acceptance data is required")
        wait("/usr/libexec/istorec/octop.sh health", "healthy", 10)
        identity = ssh("docker inspect --format '{{.Id}}' octop").stdout.strip()
        result["container_id"] = identity
        result["boot_before"] = ssh("cat /proc/sys/kernel/random/boot_id").stdout.strip()
        ssh("/etc/init.d/dockerd restart", timeout=120)
        wait("/usr/libexec/istorec/octop.sh health", "healthy")
        assert ssh("docker inspect --format '{{.Id}}' octop").stdout.strip() == identity
        result["checks"]["docker_enabled_restart"] = "PASS"
        print(args.host, "Docker enabled restart PASS", flush=True)
        ssh("/usr/libexec/istorec/octop.sh stop")
        ssh("/etc/init.d/dockerd restart", timeout=120)
        wait("/usr/libexec/istorec/octop.sh status", "exited")
        ssh("/usr/libexec/istorec/octop.sh boot")
        assert ssh("uci -q get octop.main.enabled").stdout.strip() == "0"
        assert ssh("/usr/libexec/istorec/octop.sh status").stdout.strip() == "exited"
        result["checks"]["docker_disabled_restart"] = "PASS"
        print(args.host, "Docker disabled restart PASS", flush=True)
        ssh("/usr/libexec/istorec/octop.sh start", timeout=300)
        ssh("/etc/init.d/octop enable")
        # BusyBox targets may not provide nohup. procd's reboot RPC returns
        # immediately and does not depend on a detached SSH shell surviving.
        ssh("ubus call system reboot", check=False, timeout=10)
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            try:
                p = ssh("cat /proc/sys/kernel/random/boot_id", check=False, timeout=10)
                if p.returncode == 0 and p.stdout.strip() and p.stdout.strip() != result["boot_before"]:
                    result["boot_after"] = p.stdout.strip()
                    break
            except subprocess.TimeoutExpired:
                pass
            time.sleep(3)
        assert result.get("boot_after"), "The operating system did not reboot"
        wait("/usr/libexec/istorec/octop.sh health", "healthy")
        assert ssh("docker inspect --format '{{.Id}}' octop").stdout.strip() == identity
        assert ssh("uci -q get octop.main.enabled").stdout.strip() == "1"
        code = "from pathlib import Path;assert Path('/data/.octop/acceptance-marker').read_text()=='octop-data-v1\\n';assert Path('/workspace/acceptance-marker').read_text()=='octop-workspace-v1\\n';print('PASS')"
        import shlex
        assert ssh("docker exec octop python -c " + shlex.quote(code)).stdout.strip() == "PASS"
        result["checks"]["os_reboot"] = "PASS"
        result["checks"]["persistent_files"] = "PASS"
        result["status"] = "PASS"
    except Exception as error:
        result["status"] = "FAIL"
        result["error"] = str(error)
    result["elapsed_seconds"] = round(time.monotonic() - started, 2)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(args.host, result["status"], "evidence", args.output, flush=True)
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
