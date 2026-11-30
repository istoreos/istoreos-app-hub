"""Make only the Octop task fail before downtime, retaining a foreign fixture."""
import argparse
import json
from pathlib import Path
import shlex
import time
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'checks': {}}
fixture = None
try:
    data = device.ssh('uci -q get octop.main.data_path').strip()
    assert '/Configs/octop-acceptance-' in data and data.endswith('/M3/data')
    identity = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    image = device.ssh("docker inspect --format '{{.Image}}' octop").strip()
    fixture = device.ssh('docker create --name octop-previous --label io.istoreos.octop.test=task-failure --entrypoint true ' + shlex.quote(image)).strip()
    device.session()
    previous = device.ssh('/etc/init.d/tasks task_status octop')
    form = {'cbi.submit':'1', 'cbi.apply':'upgrade', 'token': device.token, 'cbi.cbe.octop.main.enabled':'1'}
    for key in ('port','image_profile','data_path','workspace_path','enabled'):
        form['cbid.octop.main.'+key] = device.ssh('uci -q get octop.main.'+key).strip()
    code, _, _ = device.request('/cgi-bin/luci/admin/services/octop', form)
    assert code in (200,302)
    for attempt in range(45):
        raw = device.ssh('/etc/init.d/tasks task_status octop')
        current = json.loads(raw)
        if raw != previous and not current.get('running') and current.get('exit_code') is not None:
            assert current['exit_code'] != 0, 'Failed task reported success'
            break
        time.sleep(2)
    else: raise AssertionError('Failed task result missing')
    code, _, body = device.request('/cgi-bin/luci/admin/services/octop/status')
    facts = json.loads(body)
    assert code == 200 and facts['ready'] and facts['task']['exit_code'] != 0
    assert identity == device.ssh("docker inspect --format '{{.Id}}' octop").strip()
    assert fixture == device.ssh("docker inspect --format '{{.Id}}' octop-previous").strip()
    result['checks']['real_failed_task_not_reported_success'] = 'PASS'
    result['checks']['live_deployment_and_foreign_fixture_preserved'] = 'PASS'
    result['status'] = 'PASS'
except Exception as error:
    result['status'] = 'FAIL'
    result['error'] = str(error)
finally:
    if fixture:
        device.ssh('test "$(docker inspect --format \'{{index .Config.Labels "io.istoreos.octop.test"}}\' ' + shlex.quote(fixture) + ')" = task-failure && docker rm ' + shlex.quote(fixture) + ' >/dev/null')
    device.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':raise SystemExit(1)
