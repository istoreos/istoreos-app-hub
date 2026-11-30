"""Real upstream plugin upload, configuration and harness invocation on M4 data.

CONFIG is supplied over stdin by probe_plugin.py. This does not simulate a model
turn: plugin tools are called through the installed native harness directly.
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

assert os.environ.get('OCTOP_ACCEPTANCE') == 'M4'
root = Path('/data/.octop')
state = json.loads((root / '.acceptance-auth.json').read_text())
checks = {}


def mark(name):
    checks[name] = 'PASS'
    print('CHECK: ' + name, file=sys.stderr, flush=True)


def call(path, body=None, token=None, method=None, expected=(200, 201, 204), content_type='application/json'):
    headers = {'Content-Type': content_type}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    raw = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
    try:
        response = urlopen(Request('http://127.0.0.1:8088/api' + path, data=raw,
                                   headers=headers, method=method), timeout=90)
    except HTTPError as error:
        response = error
    payload = response.read()
    assert response.code in expected, 'Unexpected HTTP ' + str(response.code) + ' for ' + path
    return json.loads(payload) if payload else None


def login(account):
    return call('/auth/login', {key: account[key] for key in ('username', 'password')})['access_token']


token = login(state['admin'])
account = state['users'][0]
assert len(state['users']) == 2
agent = account['agent']
archive = base64.b64decode(CONFIG['archive'])
assert hashlib.sha256(archive).hexdigest() == CONFIG['archive_sha256']
boundary = 'octop-m4-plugin-upload'
multipart = ('--' + boundary + '\r\nContent-Disposition: form-data; name="file"; '
             'filename="demo-toolkit.zip"\r\nContent-Type: application/zip\r\n\r\n').encode()
multipart += archive + ('\r\n--' + boundary + '--\r\n').encode()
if CONFIG['phase'] == 'install':
    call('/plugins/upload', multipart, login(account), expected=(403,),
         content_type='multipart/form-data; boundary=' + boundary)
    mark('ordinary_user_plugin_install_denied')
    installed = call('/plugins', token=token)
    assert not any(item['id'] == 'demo-toolkit' for item in installed), 'Fresh demo plugin required'
    value = call('/plugins/upload', multipart, token,
                 content_type='multipart/form-data; boundary=' + boundary)
    assert value['id'] == 'demo-toolkit' and value['version'] == '0.1.0'
    call('/plugins/upload', multipart, token, expected=(409,),
         content_type='multipart/form-data; boundary=' + boundary)
    mark('native_admin_zip_install_and_duplicate_protection')
    call('/plugins/agents/' + agent + '/tools', {'plugins': {'demo-toolkit': {'tools': {
        'echo_prefix': {'enabled': True, 'config': {'prefix': 'OCTOP M4: '}},
        'text_stats': {'enabled': True}, 'get_current_time': {'enabled': False},
    }}}}, token, 'PATCH')
    mark('native_per_agent_tool_configuration_saved')

installed = call('/plugins', token=token)
item = next(item for item in installed if item['id'] == 'demo-toolkit')
assert item['loaded'] and item['version'] == '0.1.0' and not item.get('error')
directory = Path(item['path'])
assert directory.is_relative_to(root), 'Plugin must be in persistent data mount'
for name, expected in CONFIG['files_sha256'].items():
    assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == expected
tools = call('/plugins/agents/' + agent + '/tools', token=token)['tools']
echo = next(tool for tool in tools if tool['plugin_id'] == 'demo-toolkit' and tool['name'] == 'echo_prefix')
assert echo['enabled'] and echo['config'] == {'prefix': 'OCTOP M4: '}
clock = next(tool for tool in tools if tool['plugin_id'] == 'demo-toolkit' and tool['name'] == 'get_current_time')
assert not clock['enabled']
config = call('/agents/' + agent, token=token)['config']['plugins']
mark('installed_plugin_source_and_agent_configuration_readable')

from octop_harness.plugins import build_plugin_tools, collect_plugin_tool_configs, load_plugin_dir
load_plugin_dir(directory, install_deps=False)
native_tools = {tool.name: tool for tool in build_plugin_tools(agent_plugins=config)}
assert 'get_current_time' not in native_tools


async def invoke():
    invocation_config = {'configurable': {'plugin_tool_configs': collect_plugin_tool_configs(config)}}
    assert await native_tools['echo_prefix'].ainvoke({'message': 'persisted'}, config=invocation_config) == 'OCTOP M4: persisted'
    assert await native_tools['text_stats'].ainvoke({'text': 'hello octop'}) == 'characters: 11\nwords: 2'


asyncio.run(invoke())
mark('real_installed_harness_tools_return_exact_results_and_honor_disable')
print(json.dumps({'status': 'PASS', 'checks': checks, 'upstream_commit': CONFIG['upstream_commit'],
                  'plugin_files_sha256': CONFIG['files_sha256'],
                  'invocation': 'native harness directly; no model-driven selection claimed'}))
