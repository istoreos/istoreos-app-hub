"""Real Docker transactions, controlled CLI faults, real signals and data checks.

Only the dedicated M4 acceptance deployment is allowed. No application secrets,
archive contents or raw Docker logs are included in results.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import time
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--suite', choices=('guards', 'recovery', 'lifecycle', 'all'), default='all')
args = parser.parse_args()
device = Device(args.host)
tests = Path(__file__).parent
runtime = '/usr/libexec/istorec/octop.sh'
result = {'host': args.host, 'checks': {}}
temporary = None
core = 'CONFIG = {"phase":"check"}\n' + (tests / 'device_core_acceptance.py').read_text()
fixture = (tests / 'device_recovery_fixture.py').read_bytes()


def persist():
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')


def inspect():
    return json.loads(device.ssh("docker inspect --format '{{json .}}' octop"))


def wait_healthy():
    deadline = time.monotonic() + 250
    while time.monotonic() < deadline:
        try:
            facts = inspect()
            if facts['State']['Running'] and facts['State'].get('Health', {}).get('Status') == 'healthy':
                return facts
        except subprocess.CalledProcessError:
            pass
        time.sleep(1)
    raise AssertionError('Restored deployment did not reach health')


def verify_data():
    wait_healthy()
    integrity = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M6 -i octop python - check', fixture))
    native = json.loads(device.ssh('docker exec -e OCTOP_ACCEPTANCE=M4 -i octop python -', core.encode()))
    return {'integrity': integrity, 'real_core_history_and_files': native['status']}


def set_option(key, value):
    assert key in ('port', 'image_profile')
    device.ssh('uci -q set ' + shlex.quote('octop.main.' + key + '=' + value) + ' && uci -q commit octop')


def mode(value):
    assert value in ('none', 'pull', 'digest', 'space', 'create', 'write', 'health', 'pause', 'corrupt')
    device.ssh('printf %s ' + shlex.quote(value) + ' > ' + shlex.quote(temporary + '/mode') +
               ' && : > ' + shlex.quote(temporary + '/commands') +
               ' && rm -f ' + ' '.join(shlex.quote(temporary + '/' + name) for name in ('ready', 'release', 'released', 'exit', 'pid', 'locker-exited')))


def environment():
    return 'env ' + ' '.join(shlex.quote(key + '=' + value) for key, value in {
        'PATH': temporary + ':/usr/sbin:/usr/bin:/sbin:/bin', 'OCTOP_FAULT_ROOT': temporary,
        'OCTOP_REAL_TAR': real_tar, 'OCTOP_REAL_DF': real_df}.items())


def rejected(command=None):
    command = command or environment() + ' ' + runtime + ' upgrade'
    # Capture output privately on the device; return only a numeric exit status.
    raw = device.ssh(command + ' > ' + shlex.quote(temporary + '/operation.log') +
                     ' 2>&1; value=$?; printf "%s" "$value"')
    assert raw.strip().isdigit() and int(raw) != 0, 'Injected failure unexpectedly succeeded'
    return int(raw)


def commands():
    return device.ssh('cat ' + shlex.quote(temporary + '/commands')).splitlines()


def assert_old(facts, stopped=False):
    current = inspect()
    assert current['Id'] == facts['Id'], 'Old container identity was not restored'
    assert current['State']['Running'] == (not stopped), 'Old running state was not restored'
    for key, label in (('port', 'port'), ('image_profile', 'profile')):
        assert device.ssh('uci -q get octop.main.' + key).strip() == facts['Config']['Labels']['io.istoreos.octop.' + label]
    return current


def ready(path):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if device.ssh('if test -f ' + shlex.quote(path) + '; then printf ready; fi').strip() == 'ready':
            return
        time.sleep(0.3)
    raise AssertionError('Controlled transaction barrier did not become ready')


try:
    data = device.ssh('uci -q get octop.main.data_path').strip()
    assert re.fullmatch(r'/mnt/[A-Za-z0-9_.-]+/Configs/octop-acceptance-[0-9]{8}/M4/data', data)
    facts = wait_healthy()
    assert facts['Config']['Labels']['io.istoreos.octop.owner'] == 'octop'
    assert facts['Config']['Labels']['io.istoreos.octop.profile'] == 'lite'
    device.ssh('test ! -d /etc/octop/transaction')
    temporary = device.ssh('mktemp -d /tmp/octop-m6.XXXXXX').strip()
    assert re.fullmatch(r'/tmp/octop-m6\.[A-Za-z0-9]+', temporary)
    for local, name in (('recovery-docker.sh', 'docker'), ('recovery-tar.sh', 'tar'), ('recovery-df.sh', 'df'), ('device_recovery_fixture.py', 'fixture.py')):
        device.ssh('cat > ' + shlex.quote(temporary + '/' + name) + ' && chmod 0700 ' + shlex.quote(temporary + '/' + name), (tests / local).read_bytes())
    real_tar, real_df = [device.ssh('command -v ' + name).strip() for name in ('tar', 'df')]
    assert real_tar in ('/bin/tar', '/usr/bin/tar') and real_df in ('/bin/df', '/usr/bin/df')
    assert device.ssh('command -v setsid').strip(), 'Acceptance detach tool unavailable'
    result['baseline'] = verify_data()
    if args.suite in ('guards', 'all'):
        for name in ('pull', 'digest', 'space'):
            before = inspect()
            mode(name)
            code = rejected()
            assert_old(before)
            assert 'stop' not in commands(), 'Preflight failure stopped live service'
            device.ssh('test ! -d /etc/octop/transaction')
            result['checks']['preflight-' + name] = {'status': 'PASS', 'exit_code': code, 'old_service_not_stopped': True}
            persist()
        mode('none')
        old_port = device.ssh(runtime + ' port').strip()
        ports = []
        for line in device.ssh('netstat -ltn').splitlines():
            fields = line.split()
            if len(fields) >= 4:
                value = fields[3].rsplit(':', 1)[-1]
                if value.isdigit() and 1024 <= int(value) <= 65535 and value != old_port:
                    ports.append(value)
        assert ports, 'A second real listener is required for the occupied-port guard test'
        before = inspect()
        try:
            set_option('port', ports[0])
            code = rejected()
            assert 'stop' not in commands()
        finally:
            set_option('port', old_port)
        assert_old(before)
        result['checks']['real-occupied-port-rejected'] = {'status': 'PASS', 'existing_listener_port': ports[0], 'exit_code': code}
        persist()
        # A real second process holds the kernel flock; no lock-file deletion.
        locker = 'exec 9>/etc/octop/lock; flock -n 9 || exit 1; touch ' + shlex.quote(temporary + '/ready') + '; count=0; while test ! -f ' + shlex.quote(temporary + '/release') + ' && test "$count" -lt 120; do sleep 1; count=$((count + 1)); done; touch ' + shlex.quote(temporary + '/locker-exited')
        device.ssh('setsid sh -c ' + shlex.quote(locker) + ' >/dev/null 2>&1 </dev/null &')
        ready(temporary + '/ready')
        before = inspect()
        code = rejected(runtime + ' restart')
        device.ssh('touch ' + shlex.quote(temporary + '/release'))
        ready(temporary + '/locker-exited')
        assert_old(before)
        result['checks']['kernel-exclusive-lock'] = {'status': 'PASS', 'exit_code': code}
        persist()
    if args.suite in ('recovery', 'all'):
        for name in ('create', 'write', 'health'):
            before = inspect()
            mode(name)
            set_option('image_profile', 'full')
            code = rejected()
            wait_healthy()
            assert_old(before)
            trace = commands()
            assert trace.count('snapshot-without-writer') == 2 and 'snapshot-with-writer' not in trace
            result['checks']['candidate-' + name] = {'status': 'PASS', 'exit_code': code,
                'real_stopped_writer_snapshots': 2, 'restored': verify_data()}
            persist()
        for signal in ('TERM', 'KILL'):
            before = inspect()
            mode('pause')
            job = environment() + ' ' + runtime + ' upgrade & child=$!; printf "%s" "$child" > ' + shlex.quote(temporary + '/pid') + '; wait "$child"; value=$?; printf "%s" "$value" > ' + shlex.quote(temporary + '/exit')
            device.ssh('setsid sh -c ' + shlex.quote(job) + ' >' + shlex.quote(temporary + '/job.log') + ' 2>&1 </dev/null &')
            ready(temporary + '/ready')
            assert device.ssh('cat /etc/octop/transaction/phase').strip() == 'candidate'
            backup = device.ssh('cat /etc/octop/transaction/backup_data').strip()
            assert backup.startswith(data + '-octop-backups/')
            device.ssh('cd ' + shlex.quote(backup) + ' && sha256sum -c SHA256SUMS >/dev/null')
            pid = device.ssh('cat ' + shlex.quote(temporary + '/pid')).strip()
            assert pid.isdigit()
            process = device.ssh('tr "\\000" " " < /proc/' + pid + '/cmdline')
            assert 'octop' in process and 'upgrade' in process
            device.ssh('kill -' + signal + ' ' + pid + '; touch ' + shlex.quote(temporary + '/release'))
            ready(temporary + '/released'); ready(temporary + '/exit')
            mode('none')
            device.ssh(runtime + ' start')
            wait_healthy(); assert_old(before)
            device.ssh('test ! -d /etc/octop/transaction')
            result['checks']['signal-' + signal] = {'status': 'PASS', 'real_signal': signal, 'restored': verify_data()}
            persist()
        before = inspect()
        mode('corrupt')
        rejected()
        backup = device.ssh('cat /etc/octop/transaction/backup_data').strip()
        assert backup.startswith(data + '-octop-backups/')
        device.ssh('test -f ' + shlex.quote(backup + '/data.tar.m6-intact'))
        phase = device.ssh('cat /etc/octop/transaction/phase').strip()
        assert phase == 'restoring'
        mode('none')
        rejected(runtime + ' upgrade')
        assert device.ssh('cat /etc/octop/transaction/phase').strip() == phase
        device.session()
        code, _, payload = device.request('/cgi-bin/luci/admin/services/octop/status')
        assert code == 200 and json.loads(payload)['recovery_pending']
        device.close(); device.sid = None
        device.ssh('mv ' + shlex.quote(backup + '/data.tar.m6-intact') + ' ' + shlex.quote(backup + '/data.tar'))
        device.ssh(runtime + ' start')
        wait_healthy(); assert_old(before)
        result['checks']['recovery-checksum-failure-blocks-overwrite'] = {'status': 'PASS', 'recovery_point_retained': True,
            'luci_pending_recovery_visible': True, 'restored_after_fixture_repair': verify_data()}
        persist()
    if args.suite in ('lifecycle', 'all'):
        mode('create')
        device.ssh(runtime + ' stop')
        before = inspect()
        set_option('image_profile', 'full')
        rejected()
        assert_old(before, stopped=True)
        assert device.ssh('uci -q get octop.main.enabled').strip() == '0'
        mode('none'); device.ssh(runtime + ' start')
        result['checks']['failed-upgrade-preserves-disabled-state'] = {'status': 'PASS', 'restored': verify_data()}
        # Actual reverse profile failure: healthy full -> failed lite -> old full.
        set_option('image_profile', 'full'); device.ssh(runtime + ' upgrade')
        before = wait_healthy(); mode('create'); set_option('image_profile', 'lite')
        rejected(); wait_healthy(); assert_old(before)
        result['checks']['full-to-lite-failure-restores-full'] = {'status': 'PASS', 'restored': verify_data()}
        mode('none'); set_option('image_profile', 'lite'); device.ssh(runtime + ' upgrade')
        old_port = device.ssh(runtime + ' port').strip()
        # Use a known free alternate port, with real runtime collision checks.
        new_port = '18090' if old_port != '18090' else '18091'
        set_option('port', new_port); device.ssh(runtime + ' upgrade')
        assert device.ssh(runtime + ' port').strip() == new_port
        first = verify_data()
        set_option('port', old_port); device.ssh(runtime + ' upgrade')
        assert device.ssh(runtime + ' port').strip() == old_port
        result['checks']['actual-port-change-and-return'] = {'status': 'PASS', 'new_port': new_port, 'restored': first}
        before = inspect()
        device.ssh(runtime + ' rm')
        device.ssh('test -f ' + shlex.quote(data + '/.acceptance-auth.json'))
        device.ssh(runtime + ' install')
        assert inspect()['Id'] != before['Id']
        result['checks']['remove-reinstall-keeps-real-data'] = {'status': 'PASS', 'restored': verify_data()}
        persist()
    device.ssh('test ! -d /etc/octop/transaction')
    result['status'] = 'PASS'
except subprocess.CalledProcessError as error:
    trace = error.stderr.decode(errors='replace') if isinstance(error.stderr, bytes) else str(error.stderr)
    result.update(status='FAIL', error='Controlled recovery command failed',
        source_lines=re.findall(r'File "<stdin>", line (\d+)', trace),
        safe_error_flags={'checksum': 'checksum' in trace.lower(), 'lock': 'Another Octop operation' in trace})
except Exception as error:
    result.update(status='FAIL', error=str(error) if isinstance(error, AssertionError) else type(error).__name__)
finally:
    if device.sid:
        device.close()
    # Preserve fault logs and any recovery journal on failure; never discard a
    # recovery point just to make a test look clean.
    if temporary and result.get('status') == 'PASS':
        device.ssh('rm -rf ' + shlex.quote(temporary))
    elif temporary:
        device.ssh('touch ' + shlex.quote(temporary + '/release'))
        result['private_fault_directory_retained'] = temporary
    persist()
print(json.dumps(result, indent=2))
if result['status'] != 'PASS':
    raise SystemExit(1)
