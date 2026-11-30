"""M3 transport fixture only: no inference, no external service, no real key.

Octop requires a configured model to build an Agent, even for its upload API.
M4 must replace this explicit fixture with a real provider and real responses.
"""
import json
import os
from pathlib import Path
import time
from urllib.request import Request, urlopen

assert os.environ.get('OCTOP_ACCEPTANCE') == 'M3'
state = json.loads(Path('/data/.octop/.acceptance-persistence.json').read_text())
token = None

def api(path, body=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    with urlopen(Request('http://127.0.0.1:8088/api' + path,
                         data=json.dumps(body).encode() if body is not None else None,
                         headers=headers, method=method), timeout=90) as response:
        raw = response.read()
        return json.loads(raw) if raw else None

token = api('/auth/login', {key: state[key] for key in ('username', 'password')})['access_token']
name = 'octop-entry-fixture'
providers = api('/admin/providers')
if not any(provider['name'] == name for provider in providers):
    api('/admin/providers', {'name': name, 'kind': 'openai',
        'base_url': 'http://127.0.0.1:9/v1', 'api_key': 'not-a-real-key',
        'models': [{'id': 'transport-only', 'name': 'M3 transport only (no inference)', 'enabled': True}],
        'note': 'Acceptance fixture only. No inference. M4 real Provider gate remains pending.'})
api('/providers/active-model', {'provider_name': name, 'model': 'transport-only'}, 'PUT')
status_path = '/agents/' + state['agent'] + '/status'
if api(status_path)['state'] != 'running':
    api('/agents/' + state['agent'] + '/start', {})
for attempt in range(30):
    if api(status_path)['state'] == 'running':
        break
    time.sleep(2)
else:
    raise AssertionError('Transport fixture Agent did not start')
print('PASS M3 transport-only Agent configured; no inference attempted; real Provider NOT tested')
