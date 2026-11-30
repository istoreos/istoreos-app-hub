"""Reuse authorized KaiPlus provider read-only; never print or persist its key."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tomllib
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--phase', choices=('run', 'check'), default='run')
parser.add_argument('--recreate', action='store_true')
args = parser.parse_args()
source = Device('192.168.30.7')
device = Device(args.host)
result = {'host': args.host, 'checks': {}}
source_paths = ['/mnt/mise-runtime/Configs/KAIPlus/config/config.toml',
                '/mnt/mise-runtime/Configs/KAIPlus/config/.env']
source_before = []


def execute(phase, provider=None):
    script = 'CONFIG = ' + repr({'phase': phase, 'provider': provider}) + '\n'
    script += Path(__file__).with_name('device_core_acceptance.py').read_text()
    return json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python -', script.encode()))


try:
    data = device.ssh('uci -q get octop.main.data_path').strip()
    assert '/Configs/octop-acceptance-' in data and data.endswith('/M4/data'), 'Dedicated M4 data required'
    provider = None
    if args.phase == 'run':
        raw, envraw = [source.ssh('cat ' + path) for path in source_paths]
        source_before = [hashlib.sha256(value.encode()).hexdigest() for value in (raw, envraw)]
        parsed = tomllib.loads(raw)
        env = {}
        for line in envraw.splitlines():
            if '=' in line and not line.lstrip().startswith('#'):
                key, value = line.split('=', 1)
                env[key.strip()] = value.strip().strip('"').strip("'")
        provider_name, model = parsed['default_model'].split('/', 1)
        entry = next(value for value in parsed['providers'] if value['name'] == provider_name)
        key = env[entry['api_key_env']]
        assert key and entry['kind'] == 'openai' and model in entry['models']
        # KaiPlus stores the origin and explicit chat endpoint separately;
        # OpenAI SDKs expect the API root, including /v1 in this configuration.
        chat_url = entry.get('chat_url', '')
        base_url = chat_url[:-len('/chat/completions')] if chat_url.endswith('/chat/completions') else entry['base_url']
        provider = {'model': model, 'base_url': base_url, 'api_key': key}
    result['checks'][args.phase] = execute(args.phase, provider)
    if args.recreate:
        identity = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
        device.ssh('/usr/libexec/istorec/octop.sh restart')
        assert identity != device.ssh("docker inspect --format '{{.Id}}' octop").strip()
        result['checks']['recreated'] = execute('check')
    if source_before:
        assert source_before == [hashlib.sha256(source.ssh('cat ' + path).encode()).hexdigest() for path in source_paths]
        result['kaiplus_configuration_unchanged'] = True
    result['status'] = 'PASS'
except subprocess.CalledProcessError as error:
    trace = error.stderr.decode(errors='replace') if isinstance(error.stderr, bytes) else str(error.stderr)
    result.update(status='FAIL', error='Native core acceptance command failed',
        source_lines=re.findall(r'File "<stdin>", line (\d+)', trace),
        http_errors=re.findall(r'Unexpected HTTP \d{3} for /[A-Za-z0-9_/-]+', trace),
        safe_assertions=re.findall(r'AssertionError: (Real model stream failed: [A-Za-z_,]+|Initial real model response did not contain requested marker|Real model continuation did not retain context|Agent did not produce exact workspace output|Real model Agent did not start|Model turn did not stream text and finish)', trace))
    result['checks']['before_failure'] = {name: 'PASS' for name in re.findall(r'^CHECK: ([a-z_]+)$', trace, re.M)}
except Exception as error:
    result.update(status='FAIL', error=type(error).__name__)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
