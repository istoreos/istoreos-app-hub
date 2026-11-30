"""Exercise real CBI -> taskd -> runtime on dedicated M2/M3 fixture paths."""
import argparse
import json
from pathlib import Path
import subprocess
import time
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'checks': {}, 'tasks': []}
checks = result['checks']
page = '/cgi-bin/luci/admin/services/octop'


def settings():
    return {key: device.ssh('uci -q get octop.main.' + key).strip()
            for key in ('port', 'image_profile', 'data_path', 'workspace_path', 'enabled')}


def submit(action, values):
    form = {'cbi.submit': '1', 'cbi.apply': action, 'token': device.token,
            'cbi.cbe.octop.main.enabled': '1'}
    form.update({'cbid.octop.main.' + key: value for key, value in values.items()})
    code, _, _ = device.request(page, form)
    assert code in (200, 302), 'CBI request failed'


def raw_task():
    raw = device.ssh('/etc/init.d/tasks task_status octop 2>/dev/null || test $? -eq 1').strip()
    return json.loads(raw) if raw else {}


def task(action, values):
    previous = raw_task()
    submit(action, values)
    deadline = time.monotonic() + 360
    saw_running = False
    while time.monotonic() < deadline:
        current = raw_task()
        if current and current != previous:
            saw_running = saw_running or current.get('running', False)
            exit_code = current.get('exit_code', current.get('data', {}).get('exit_code'))
            if not current.get('running') and exit_code not in ('', None):
                result['tasks'].append({'action': action, 'exit_code': int(exit_code), 'observed_running': saw_running})
                assert int(exit_code) == 0, 'Task failed: ' + action
                return
        time.sleep(2)
    raise AssertionError('Task did not complete: ' + action)


try:
    original = settings()
    original['port'] = device.ssh('/usr/libexec/istorec/octop.sh port').strip()
    assert '/Configs/octop-acceptance-' in original['data_path'] and '/M2/data' in original['data_path'], 'Fresh M2 fixture required'
    identity = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    device.session()
    # Refresh the procd service definition after removing the old automatic
    # UCI reload trigger. This does not recreate the existing container.
    device.ssh('/etc/init.d/octop start')
    changed = dict(original, port='18089')
    submit('save', changed)
    assert settings()['port'] == '18089', 'Save did not persist the requested port'
    time.sleep(4)
    assert device.ssh('/usr/libexec/istorec/octop.sh port').strip() == original['port'], 'Save changed the live port'
    assert device.ssh("docker inspect --format '{{.Id}}' octop").strip() == identity
    code, _, body = device.request(page + '/status')
    facts = json.loads(body)
    assert code == 200 and facts['actual']['port'] == original['port'] and facts['desired']['port'] == '18089'
    assert device.ssh('uci -q get octop.main.runtime_port').strip() == original['port']
    checks['save_keeps_actual_deployment_and_entry_port'] = 'PASS'
    task('stop', changed)
    assert device.ssh('/usr/libexec/istorec/octop.sh status').strip() == 'exited'
    code, _, body = device.request(page + '/status')
    assert not json.loads(body)['ready']
    task('rm', changed)
    assert device.ssh('/usr/libexec/istorec/octop.sh status').strip() == 'uninstalled'
    checks['stop_remove_taskd_keep_data'] = 'PASS'
    assert device.ssh('test -f ' + original['data_path'] + '/.acceptance-persistence.json && echo retained').strip() == 'retained'
    fresh = dict(changed, enabled='1',
                 data_path=original['data_path'].replace('/M2/data', '/M3/data'),
                 workspace_path=original['workspace_path'].replace('/M2/workspace', '/M3/workspace'))
    device.ssh('test ! -e ' + fresh['data_path'] + ' && test ! -e ' + fresh['workspace_path'])
    task('install', fresh)
    assert device.ssh('/usr/libexec/istorec/octop.sh health').strip() == 'healthy'
    assert device.ssh('/usr/libexec/istorec/octop.sh port').strip() == fresh['port']
    checks['fresh_install_taskd_new_port'] = 'PASS'
    code, headers, body = device.request(page + '/wizard_password', {'token': device.token})
    assert code == 200 and 'no-store' in headers.get('Cache-Control', '')
    password = json.loads(body)['password']
    native = json.loads(device.ssh('/usr/libexec/istorec/octop.sh wizard-password'))['password']
    assert password == native and len(password) > 10
    code, _, status = device.request(page + '/status')
    assert password.encode() not in status
    assert password not in device.ssh('/usr/libexec/istorec/octop.sh diagnostics')
    assert password not in device.ssh('uci -q export octop')
    checks['explicit_first_run_secret_only'] = 'PASS'
    # Complete setup to exercise the UI's native login/API/upload workflow.
    script = Path(__file__).with_name('device_persistence.py').read_bytes()
    output = device.ssh('docker exec -e OCTOP_ACCEPTANCE=M2 -i octop python - seed', script)
    assert output.startswith('PASS account-login')
    checks['native_setup_for_browser'] = 'PASS'
    result['status'] = 'PASS'
except Exception as error:
    result['status'] = 'FAIL'
    result['error'] = str(error)
finally:
    device.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
