"""Stage only this candidate's files on the dedicated acceptance device."""
import argparse
from pathlib import Path
import shlex
import subprocess
import re

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
args = parser.parse_args()
ssh = ['ssh', '-o', 'BatchMode=yes', 'root@' + args.host]
guard = subprocess.check_output(ssh + ['uci -q get octop.main.data_path'], text=True).strip()
assert re.fullmatch(r'/mnt/[A-Za-z0-9_.-]+/Configs/octop-acceptance-[0-9]{8}/M[2-6]/data', guard)
root = Path(__file__).resolve().parents[1]
files = {
    root / 'octop/files/octop-runtime.sh': '/usr/share/octop/runtime.sh',
    root / 'octop/files/runtime-policy.json': '/usr/share/octop/runtime-policy.json',
    root / 'octop/files/octop.init': '/etc/init.d/octop',
    root / 'octop/files/octop-plugin.json': '/usr/share/octop/octop-plugin.json',
    root / 'app-meta-octop/logo.png': '/www/luci-static/resources/app-icons/octop.png',
}
for local in (root / 'luci-app-octop/luasrc').rglob('*'):
    if local.is_file():
        files[local] = '/usr/lib/lua/luci/' + str(local.relative_to(root / 'luci-app-octop/luasrc'))
for local, remote in files.items():
    executable = remote.endswith('.sh') or remote == '/etc/init.d/octop'
    command = ('mkdir -p ' + shlex.quote(str(Path(remote).parent)) + ' && cat > ' + shlex.quote(remote + '.next') +
               ' && chmod ' + ('0755' if executable else '0644') + ' ' + shlex.quote(remote + '.next') +
               ' && mv ' + shlex.quote(remote + '.next') + ' ' + shlex.quote(remote))
    subprocess.run(ssh + [command], input=local.read_bytes(), check=True)
subprocess.run(ssh + ['set -eu; mkdir -p /usr/share/octop/www /usr/share/linkease/apps.d /usr/share/linkeasefull/desktop-apps.d; '
    'for path in /usr/share/linkease/apps.d/40-octop.json /usr/share/linkeasefull/desktop-apps.d/40-octop.json; do '
    'if [ -e "$path" ] || [ -L "$path" ]; then '
    '[ "$(readlink "$path")" = /usr/share/octop/octop-plugin.json ] || exit 1; '
    'else ln -s /usr/share/octop/octop-plugin.json "$path"; fi; done; '
    'ln -sf /www/luci-static/resources/app-icons/octop.png /usr/share/octop/www/logo.png; '
    'rm -f /tmp/luci-indexcache /tmp/luci-indexcache.* /tmp/luci-modulecache/*'], check=True)
print(args.host, 'candidate files staged; service unchanged')
