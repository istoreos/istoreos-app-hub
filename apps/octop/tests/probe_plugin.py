"""Upload a pinned upstream example, call its real tools, repeat after recreation."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import zipfile
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--upstream', required=True, type=Path)
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--resume', action='store_true')
args = parser.parse_args()
device = Device(args.host)
commit = '3935f8438b3d9c0e7eb5c690516e52e3d97cd1fe'
# Read the exact pinned Git objects, never substitute modified working files.
files = {name: subprocess.run(['git', '-C', str(args.upstream), 'show',
         commit + ':plugins/demo-toolkit/' + name], check=True, capture_output=True).stdout
         for name in ('plugin.yaml', 'main.py')}
buffer = io.BytesIO()
with zipfile.ZipFile(buffer, 'w') as archive:
    for name, content in files.items():
        info = zipfile.ZipInfo('demo-toolkit/' + name, date_time=(2026, 1, 1, 0, 0, 0))
        archive.writestr(info, content)
config = {'archive': base64.b64encode(buffer.getvalue()).decode(),
          'archive_sha256': hashlib.sha256(buffer.getvalue()).hexdigest(),
          'files_sha256': {name: hashlib.sha256(content).hexdigest() for name, content in files.items()},
          'upstream_commit': commit}
script = Path(__file__).with_name('device_plugin_acceptance.py').read_text()
result = {'host': args.host, 'checks': {}}


def run(phase):
    payload = 'CONFIG = ' + repr({**config, 'phase': phase}) + '\n' + script
    return json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python -', payload.encode()))


try:
    for key, suffix in (('data_path', '/M4/data'), ('workspace_path', '/M4/workspace')):
        path = device.ssh('uci -q get octop.main.' + key).strip()
        assert '/Configs/octop-acceptance-' in path and path.endswith(suffix), 'Dedicated M4 fixture required'
    result['checks']['initial'] = run('check' if args.resume else 'install')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    identity = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    device.ssh('/usr/libexec/istorec/octop.sh restart')
    assert identity != device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    result['checks']['recreated'] = run('check')
    result['status'] = 'PASS'
except subprocess.CalledProcessError as error:
    trace = error.stderr.decode(errors='replace') if isinstance(error.stderr, bytes) else str(error.stderr)
    result.update(status='FAIL', error='Native plugin acceptance command failed',
                  source_lines=re.findall(r'File "<stdin>", line (\d+)', trace),
                  http_errors=re.findall(r'Unexpected HTTP \d{3} for /[A-Za-z0-9_/-]+', trace))
    result['checks']['before_failure'] = {name: 'PASS' for name in re.findall(r'^CHECK: ([a-z_]+)$', trace, re.M)}
except Exception as error:
    result.update(status='FAIL', error=str(error))
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
