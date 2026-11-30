"""Real full/lite round trip preserving real model history and enhanced caches."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--targets', default='lite,full,lite')
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'checks': []}
core = 'CONFIG = {"phase":"check"}\n' + Path(__file__).with_name('device_core_acceptance.py').read_text()
full = Path(__file__).with_name('device_full_acceptance.py').read_bytes()
deps = b'''import hashlib,importlib.util,json,shutil
from pathlib import Path
root=Path('/data/.octop');v=json.loads((root/'.acceptance-full.json').read_text())
cache=root/'embedding_models'
for name,expected in v['vector_weights_sha256'].items():
 assert hashlib.sha256((cache/name).read_bytes()).hexdigest()==expected
print(json.dumps({'chromium':bool(shutil.which('chromium')),'ocr':bool(importlib.util.find_spec('rapidocr')),'vector':bool(importlib.util.find_spec('fastembed')),'model_weights_unchanged':True}))
'''
try:
    path = device.ssh('uci -q get octop.main.data_path').strip()
    assert '/Configs/octop-acceptance-' in path and path.endswith('/M4/data')
    assert device.ssh("docker inspect --format '{{index .Config.Labels \"io.istoreos.octop.profile\"}}' octop").strip() == 'full'
    targets = args.targets.split(',')
    assert targets and all(target in ('lite', 'full') for target in targets)
    for target in targets:
        identity = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
        device.ssh('uci -q set octop.main.image_profile=' + target + ' && uci -q commit octop')
        logs = device.ssh('/usr/libexec/istorec/octop.sh upgrade')
        facts = json.loads(device.ssh("docker inspect --format '{{json .}}' octop"))
        assert identity != facts['Id'] and facts['Config']['Labels']['io.istoreos.octop.profile'] == target
        assert facts['State']['Running'] and facts['State']['Health']['Status'] == 'healthy'
        check = {'target': target, 'transaction_phases': re.findall(r'^Octop: ([a-z-]+)$', logs, re.M)}
        check['real_core_persistence'] = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python -', core.encode()))
        check['enhanced_files'] = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M5 -i octop python - verify-files', full))
        check['dependencies'] = json.loads(device.ssh('docker exec -i octop python -', deps))
        assert all(check['dependencies'][key] == (target == 'full') for key in ('chromium', 'ocr', 'vector'))
        if target == 'full':
            check['cached_local_inference'] = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M5 -i octop python - vector', full).strip().splitlines()[-1])
        result['checks'].append(check)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + '\n')
    result['status'] = 'PASS'
except subprocess.CalledProcessError as error:
    trace = error.stderr.decode(errors='replace') if isinstance(error.stderr, bytes) else str(error.stderr)
    result.update(status='FAIL', error='Native profile acceptance command failed',
                  source_lines=re.findall(r'File "<stdin>", line (\d+)', trace))
except Exception as error:
    result.update(status='FAIL', error=type(error).__name__)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
