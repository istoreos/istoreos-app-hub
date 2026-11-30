"""Exercise actual shared entry redirects and request-host handling."""
import argparse
import json
from pathlib import Path
import shlex
from urllib.parse import urlsplit
from probe_luci import Device

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--host', required=True)
parser.add_argument('--output', type=Path, required=True)
args = parser.parse_args()
device = Device(args.host)
result = {'host': args.host, 'checks': {}, 'redirects': []}
try:
    path = device.ssh('uci -q get octop.main.data_path').strip()
    assert '/Configs/octop-acceptance-' in path
    port = int(device.ssh('/usr/libexec/istorec/octop.sh port').strip())
    hostname = device.ssh('uci -q get system.@system[0].hostname').strip()
    device.session()
    for authority, expected in ((args.host + ':80', args.host), (hostname, hostname.lower()), ('[::1]:80', '::1')):
        code, headers, _ = device.request('/apps/octop/', headers={'Host': authority})
        target = urlsplit(headers.get('Location', ''))
        assert code in (301, 302, 307, 308), 'Standalone did not redirect'
        assert target.scheme == 'http' and target.hostname == expected and target.port == port and target.path == '/'
        result['redirects'].append({'host': authority, 'code': code, 'target': target.geturl()})
    result['checks']['ipv4_hostname_ipv6_request_host_actual_port_root'] = 'PASS'
    local_v6 = device.ssh("curl --noproxy '*' -g -6 -sS --max-time 5 -o /dev/null -w '%{http_code}' " + shlex.quote('http://[::1]:' + str(port) + '/'))
    assert local_v6 == '200', 'Actual IPv6 listener unavailable'
    result['checks']['actual_ipv6_http_listener'] = 'PASS'
    code, headers, _ = device.request('/apps/octop/?url=https://evil.example/')
    target = urlsplit(headers.get('Location', ''))
    # The shared gateway preserves application query parameters. Assert the
    # destination authority, not the absence of a string in an opaque query.
    assert target.hostname == args.host and target.port == port and target.path == '/', 'Untrusted query changed the redirect destination'
    code, headers, _ = device.request('/cgi-bin/luci/admin/services/linkease_apps/open?id=octop&return=https://evil.example/')
    assert code == 302 and 'evil.example' not in headers.get('Location', '')
    for authority in ('evil.example/path', 'evil.example@localhost'):
        code, headers, _ = device.request('/apps/octop/', headers={'Host': authority})
        assert code in (400, 403, 404, 421, 503), 'Malformed Host accepted: ' + str(code)
        assert 'Location' not in headers, 'Malformed Host redirected'
    result['checks']['untrusted_return_and_malformed_host_rejected'] = 'PASS'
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
