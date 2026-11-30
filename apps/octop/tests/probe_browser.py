"""Launch the dedicated browser client without putting credentials in argv/logs."""
import argparse
import base64
import json
from pathlib import Path
import shlex
import re
import subprocess
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--suite', choices=('entry', 'auth'), default='entry')
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'status': 'FAIL'}
try:
    data = device.ssh('uci -q get octop.main.data_path').strip()
    assert '/Configs/octop-acceptance-' in data, 'Dedicated acceptance data required'
    policy = json.loads(device.ssh('cat /usr/share/octop/runtime-policy.json'))
    arch = device.ssh('uname -m').strip()
    image = policy['images']['full'][arch]['config_digest']
    account_file = '/.acceptance-auth.json' if args.suite == 'auth' else '/.acceptance-persistence.json'
    account = json.loads(device.ssh('cat ' + shlex.quote(data + account_file)))
    if args.suite == 'auth':
        account = account['admin']
    account = {key: account[key] for key in ('username', 'password')}
    port = device.ssh('/usr/libexec/istorec/octop.sh port').strip()
    if args.suite == 'entry':
        device.session()
        task = json.loads(device.ssh('/etc/init.d/tasks task_status octop'))
    else:
        task = {}
    config = {'sid': device.sid, 'router': device.base, 'app': device.base + ':' + port,
              'port': port, 'account': account, 'last_task_failed': task.get('exit_code', 0) != 0}
    source = 'auth_browser.py' if args.suite == 'auth' else 'browser_acceptance.py'
    script = 'CONFIG = ' + repr(config) + '\n' + Path(__file__).with_name(source).read_text()
    command = ('docker run --rm -i --name octop-browser-acceptance --label io.istoreos.octop.test=browser '
               '--user 1000:1000 --read-only --cap-drop ALL --security-opt no-new-privileges '
               '--memory 1g --pids-limit 512 --shm-size 1g --tmpfs /tmp:rw,size=512m,mode=1777 '
               '--env HOME=/tmp --entrypoint python ' + shlex.quote(image) + ' -')
    proc = subprocess.run(['ssh', '-o', 'BatchMode=yes', 'root@' + args.host, command],
                          input=script.encode(), capture_output=True, timeout=360)
    if proc.returncode:
        # Playwright traces can contain token-bearing URLs. Record only the
        # error class and safe final assertion source, never raw traces.
        error = proc.stderr.decode(errors='replace')
        result['checks'] = {name: 'PASS' for name in re.findall(r'^CHECK: ([a-z_]+)$', error, re.M)}
        result['source_lines'] = re.findall(r'File "<stdin>", line (\d+)', error)
        result['safe_errors'] = re.findall(r'Upload failed: \d{3}|Download bytes differ|WebSocket timed out|WebSocket failed|Native API login failed', error)
        safe = [line.strip() for line in error.splitlines() if line.startswith(('AssertionError', 'playwright._impl._errors.'))]
        raise RuntimeError('Browser client failed: ' + ('; '.join(line.split(':')[0] for line in safe) or 'see sanitized step evidence'))
    browser = json.loads(proc.stdout)
    screenshot = browser.pop('luci_screenshot', None)
    if screenshot:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.with_suffix('.png').write_bytes(base64.b64decode(screenshot))
    result.update(browser)
except Exception as error:
    result['error'] = str(error)
finally:
    device.close()
    # Kill only this exact labeled test client if the controller timed out.
    device.ssh('if [ "$(docker inspect --format \'{{index .Config.Labels "io.istoreos.octop.test"}}\' octop-browser-acceptance 2>/dev/null)" = browser ]; then docker rm -f octop-browser-acceptance >/dev/null; fi')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
