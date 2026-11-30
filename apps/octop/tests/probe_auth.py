"""Create only a fresh M4 dataset; verify native auth before/after recreation."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--resume', action='store_true')
parser.add_argument('--phase', choices=('seed', 'seed-users', 'check', 'auth-check'), default='seed')
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'checks': {}}
try:
    data = device.ssh('uci -q get octop.main.data_path').strip()
    workspace = device.ssh('uci -q get octop.main.workspace_path').strip()
    assert '/Configs/octop-acceptance-' in data, 'Dedicated fixture required'
    if args.resume:
        assert data.endswith('/M4/data') and workspace.endswith('/M4/workspace')
    else:
        assert data.endswith('/M3/data'), 'Fresh dedicated M3 fixture required'
        new_data, new_workspace = data.replace('/M3/data', '/M4/data'), workspace.replace('/M3/workspace', '/M4/workspace')
        device.ssh('test ! -e ' + shlex.quote(new_data) + ' && test ! -e ' + shlex.quote(new_workspace))
        device.ssh('/usr/libexec/istorec/octop.sh rm')
        device.ssh('uci -q set ' + shlex.quote('octop.main.data_path=' + new_data) +
                   ' && uci -q set ' + shlex.quote('octop.main.workspace_path=' + new_workspace) + ' && uci -q commit octop')
        device.ssh('/usr/libexec/istorec/octop.sh install')
    script = Path(__file__).with_name('device_auth_acceptance.py').read_bytes()
    seed = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python - ' + args.phase, script))
    result['checks'][args.phase] = seed
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    identity = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    device.ssh('/usr/libexec/istorec/octop.sh restart')
    assert identity != device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    phase = 'auth-check' if args.phase == 'auth-check' else 'check'
    check = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python - ' + phase, script))
    result['checks']['recreated'] = check
    result['status'] = 'PASS'
except subprocess.CalledProcessError as error:
    # No raw stdout or body; secrets are never included in evidence. Preserve
    # only exception class and source line to guide a controlled diagnosis.
    import re
    result['status'] = 'FAIL'
    trace = error.stderr.decode(errors='replace') if isinstance(error.stderr, bytes) else str(error.stderr)
    result['source_lines'] = re.findall(r'File "<stdin>", line (\d+)', trace)
    result['http_errors'] = re.findall(r'Unexpected HTTP \d{3} for /[A-Za-z0-9_/-]+', trace)
    result['checks']['before_failure'] = {name: 'PASS' for name in re.findall(r'^CHECK: ([a-z_]+)$', trace, re.M)}
    result['error'] = 'Native auth acceptance command failed'
except Exception as error:
    result['status'] = 'FAIL'
    result['error'] = str(error)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS': raise SystemExit(1)
