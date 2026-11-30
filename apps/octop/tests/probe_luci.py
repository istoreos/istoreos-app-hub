"""Use a short-lived root LuCI session on a dedicated acceptance deployment."""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import shlex
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Device:
    def __init__(self, host):
        self.host, self.sid, self.token = host, None, secrets.token_hex(24)
        self.base = 'http://' + host
        self.opener = build_opener(NoRedirect)

    def ssh(self, command, data=None):
        return subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                               'root@' + self.host, command], input=data,
                              capture_output=True, check=True).stdout.decode()

    def ubus(self, method, value):
        return json.loads(self.ssh('ubus call session ' + method + ' ' + shlex.quote(json.dumps(value))) or '{}')

    def session(self):
        self.sid = self.ubus('create', {'timeout': 1800})['ubus_rpc_session']
        self.ubus('set', {'ubus_rpc_session': self.sid, 'values': {'username': 'root', 'token': self.token}})
        for scope in ('access-group', 'ubus', 'uci'):
            self.ubus('grant', {'ubus_rpc_session': self.sid, 'scope': scope, 'objects': [['*', '*']]})

    def request(self, path, form=None, auth=True, headers=None):
        combined = dict(headers or {})
        if auth:
            combined['Cookie'] = 'sysauth_http=' + self.sid
        req = Request(self.base + path, data=urlencode(form).encode() if form is not None else None,
                      headers=combined)
        try:
            response = self.opener.open(req, timeout=60)
        except HTTPError as error:
            response = error
        return response.code, response.headers, response.read()

    def close(self):
        if self.sid:
            self.ubus('destroy', {'ubus_rpc_session': self.sid})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    device = Device(args.host)
    result = {'host': args.host, 'checks': {}}
    checks = result['checks']
    page = '/cgi-bin/luci/admin/services/octop'
    try:
        path = device.ssh('uci -q get octop.main.data_path').strip()
        assert '/Configs/octop-acceptance-' in path, 'Dedicated data required'
        identity = device.ssh("docker inspect --format '{{.Id}}' octop").strip()
        config_hash = hashlib.sha256(device.ssh('uci -q export octop').encode()).hexdigest()
        device.session()
        code, _, html = device.request(page)
        assert code == 200 and b'id="octop-status"' in html, 'Management page did not render'
        checks['management_page'] = 'PASS'
        code, _, data = device.request(page + '/status')
        assert code == 200, 'Status request failed'
        facts = json.loads(data)
        assert facts['ready'] and facts['actual']['port'] == device.ssh('/usr/libexec/istorec/octop.sh port').strip()
        assert b'password' not in data.lower() and b'Env' not in data
        checks['actual_readonly_status'] = 'PASS'
        code, _, _ = device.request(page + '/status', auth=False)
        assert code in (302, 403), 'Anonymous management access allowed'
        code, _, _ = device.request(page + '/status', {'token': device.token})
        assert code == 405, 'Status accepted POST'
        code, headers, _ = device.request(page + '/wizard_password')
        assert code == 405 and 'no-store' in headers.get('Cache-Control', ''), 'Wizard accepted GET or cache enabled'
        code, _, _ = device.request(page + '/wizard_password', {'token': 'wrong'})
        assert code == 403, 'Wizard accepted wrong CSRF token'
        code, headers, data = device.request(page + '/wizard_password', {'token': device.token})
        assert code == 409 and b'password' not in data, 'Completed setup exposed a password'
        checks['session_method_csrf_closed_wizard'] = 'PASS'
        assert identity == device.ssh("docker inspect --format '{{.Id}}' octop").strip()
        assert config_hash == hashlib.sha256(device.ssh('uci -q export octop').encode()).hexdigest()
        checks['queries_do_not_mutate'] = 'PASS'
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


if __name__ == '__main__':
    main()
