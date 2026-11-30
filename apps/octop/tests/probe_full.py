"""Execute full capabilities on owned acceptance data and verify recreation."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--phases', default='browser,desktop,ocr,vector-download')
parser.add_argument('--recreate', action='store_true')
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'checks': {}}
script = Path(__file__).with_name('device_full_acceptance.py').read_bytes()


def execute(phase):
    assert phase in ('browser', 'desktop', 'ocr', 'vector-download', 'vector', 'verify-files')
    raw = device.ssh('docker exec -e OCTOP_ACCEPTANCE=M5 -i octop python - ' + phase, script)
    return json.loads(raw.strip().splitlines()[-1])


try:
    path = device.ssh('uci -q get octop.main.data_path').strip()
    assert '/Configs/octop-acceptance-' in path and path.endswith('/M4/data')
    facts = json.loads(device.ssh("docker inspect --format '{{json .}}' octop"))
    assert facts['Config']['Labels']['io.istoreos.octop.owner'] == 'octop'
    assert facts['Config']['Labels']['io.istoreos.octop.profile'] == 'full'
    assert facts['HostConfig']['ReadonlyRootfs'] and facts['Config']['User'] == '1000:1000'
    assert set(facts['HostConfig']['PortBindings']) == {'8088/tcp'}
    mounts = {mount['Destination']: mount for mount in facts['Mounts'] if mount['Type'] == 'bind'}
    assert set(mounts) == {'/data/.octop', '/workspace', '/root', '/opt/octop-desktop/panel', '/etc/passwd', '/etc/group'}
    assert not mounts['/etc/passwd']['RW'] and not mounts['/etc/group']['RW']
    assert mounts['/root']['Source'] == path + '/desktop-home'
    assert mounts['/opt/octop-desktop/panel']['Source'] == path + '/desktop-home/panel'
    for phase in args.phases.split(','):
        result['checks'][phase] = execute(phase)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + '\n')
    if args.recreate:
        identity = facts['Id']
        device.ssh('/usr/libexec/istorec/octop.sh restart')
        assert identity != device.ssh("docker inspect --format '{{.Id}}' octop").strip()
        for phase in ('verify-files', 'browser', 'ocr', 'vector', 'desktop'):
            result['checks']['recreated-' + phase] = execute(phase)
    resource = device.ssh("docker exec octop sh -c 'cat /sys/fs/cgroup/memory.peak; cat /sys/fs/cgroup/memory.events'").splitlines()
    result['memory_peak_bytes'] = int(resource[0])
    result['memory_events'] = {line.split()[0]: int(line.split()[1]) for line in resource[1:]}
    assert result['memory_events']['oom_kill'] == 0 and result['memory_events']['oom'] == 0
    result['status'] = 'PASS'
    for name in ('browser.png', 'desktop.jpg'):
        if (name == 'browser.png' and 'browser' in result['checks']) or (name == 'desktop.jpg' and 'desktop' in result['checks']):
            raw = device.ssh('docker exec octop base64 /workspace/m5-full/' + name)
            args.output.with_name(args.output.stem + '-' + name).write_bytes(base64.b64decode(raw))
except subprocess.CalledProcessError as error:
    trace = error.stderr.decode(errors='replace') if isinstance(error.stderr, bytes) else str(error.stderr)
    result.update(status='FAIL', error='Native full acceptance command failed',
        source_lines=re.findall(r'File "<stdin>", line (\d+)', trace),
        exception_classes=re.findall(r'\b([A-Za-z]+(?:Error|Exception)):', trace)[-8:],
        read_only_error='Read-only file system' in trace,
        safe_assertions=re.findall(r'AssertionError: (OCR did not recognize fixed sample|Local semantic retrieval missed known router document|Local inference attempted a network connection|Model cache changed across recreation)', trace))
except Exception as error:
    result.update(status='FAIL', error=type(error).__name__)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
