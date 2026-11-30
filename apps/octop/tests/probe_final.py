"""Final real LuCI apply and authenticated data checks after M6 completes."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'checks': {}}
tests = Path(__file__).parent
try:
    path = device.ssh('uci -q get octop.main.data_path').strip()
    assert re.fullmatch(r'/mnt/[A-Za-z0-9_.-]+/Configs/octop-acceptance-[0-9]{8}/M4/data', path)
    device.ssh('test ! -d /etc/octop/transaction')
    # Invalidate generated test JWTs that native WS access logs may contain.
    # Keep the new generated password private and durable before changing it.
    rotate = (tests / 'device_auth_acceptance.py').read_text().split("if sys.argv[1] == 'seed':")[0]
    rotate += '''
state = json.loads(record.read_text())
old_token = login(state['admin'])
old_password = state['admin']['password']
state['admin']['password'] = secrets.token_urlsafe(28)
pending = record.with_name('.acceptance-auth.pending.json')
pending.write_text(json.dumps(state)); pending.chmod(0o600)
call('/auth/change-password', {'old_password':old_password,'new_password':state['admin']['password']}, old_token)
pending.replace(record)
denied('/auth/me', token=old_token)
assert call('/auth/me', token=login(state['admin']))[0]['username']==state['admin']['username']
print(json.dumps({'status':'PASS','generated_test_tokens_invalidated':True}))
'''
    result['checks']['test_session_cleanup'] = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python -', rotate.encode()))
    before = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    device.session()
    previous = device.ssh('/etc/init.d/tasks task_status octop')
    form = {'cbi.submit': '1', 'cbi.apply': 'upgrade', 'token': device.token,
            'cbi.cbe.octop.main.enabled': '1'}
    for key in ('port', 'image_profile', 'data_path', 'workspace_path', 'enabled'):
        form['cbid.octop.main.' + key] = device.ssh('uci -q get octop.main.' + key).strip()
    code, _, _ = device.request('/cgi-bin/luci/admin/services/octop', form)
    assert code in (200, 302)
    deadline = time.monotonic() + 360
    while time.monotonic() < deadline:
        raw = device.ssh('/etc/init.d/tasks task_status octop')
        current = json.loads(raw)
        if raw != previous and not current.get('running') and current.get('exit_code') is not None:
            assert current['exit_code'] == 0, 'Final real taskd apply failed'
            break
        time.sleep(2)
    else:
        raise AssertionError('Final taskd apply did not finish')
    assert before != device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    code, _, payload = device.request('/cgi-bin/luci/admin/services/octop/status')
    facts = json.loads(payload)
    assert code == 200 and facts['ready'] and facts['task']['exit_code'] == 0
    assert not facts['recovery_pending'] and not facts['actual']['oom_killed']
    assert facts['actual']['image_profile'] == 'lite'
    code, _, page = device.request('/cgi-bin/luci/admin/services/octop')
    assert code == 200 and b'id="octop-resource"' in page and b'id="octop-recovery"' in page
    result['checks']['real_luci_taskd_apply_and_final_status'] = 'PASS'
    for name, script, command in (
        ('native_accounts_and_acl', (tests / 'device_auth_acceptance.py').read_bytes(), 'docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python - check'),
        ('real_history_and_outputs', ('CONFIG={"phase":"check"}\n' + (tests / 'device_core_acceptance.py').read_text()).encode(), 'docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python -'),
        ('all_sqlite_integrity', (tests / 'device_recovery_fixture.py').read_bytes(), 'docker exec -e OCTOP_ACCEPTANCE=M6 -i octop python - check'),
    ):
        result['checks'][name] = json.loads(device.ssh(command, script))
    result['diagnostics'] = device.ssh('/usr/libexec/istorec/octop.sh diagnostics').splitlines()
    assert not any(word in '\n'.join(result['diagnostics']).lower() for word in ('password', 'api_key', 'authorization', 'bearer'))
    result['status'] = 'PASS'
except subprocess.CalledProcessError as error:
    trace = error.stderr.decode(errors='replace') if isinstance(error.stderr, bytes) else str(error.stderr)
    result.update(status='FAIL', error='Final native verification command failed',
                  source_lines=re.findall(r'File "<stdin>", line (\d+)', trace))
except Exception as error:
    result.update(status='FAIL', error=str(error) if isinstance(error, AssertionError) else type(error).__name__)
finally:
    device.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
