"""Run inside the dedicated M2 container. Fixture history is NOT a model test."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
from urllib.request import Request, urlopen

root = Path('/data/.octop')
record = root / '.acceptance-persistence.json'
token = None

def api(path, body=None, method=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = Request('http://127.0.0.1:8088/api' + path,
                  data=json.dumps(body).encode() if body is not None else None,
                  headers=headers, method=method)
    with urlopen(req, timeout=90) as response:
        data = response.read()
        return json.loads(data) if data else None

assert os.environ.get('OCTOP_ACCEPTANCE') == 'M2', 'Explicit fixture opt-in required'
if sys.argv[1] == 'seed':
    assert api('/setup/status')['setup_required'], 'Use fresh acceptance data'
    from octop.infra.setup.password_file import read_password
    token = api('/setup/verify-password', {'password': read_password(root)})['wizard_token']
    api('/setup/database', {'driver': 'sqlite'})
    state = {'username': 'octop_acceptance', 'password': secrets.token_urlsafe(28)}
    record.write_text(json.dumps(state))
    record.chmod(0o600)
    admin = api('/setup/initial-admin', {**state, 'locale': 'en'})
    token = admin['access_token']
    api('/setup/finish', {})
    api('/preferences', {'timezone': 'Asia/Shanghai', 'onboarding_completed': True}, 'PATCH')
    agents = api('/agents')
    if isinstance(agents, dict):
        agents = agents.get('agents', agents.get('items'))
    state['agent'] = agents[0]['agent_id']
    state['thread'] = api('/agents/' + state['agent'] + '/threads', {})['thread_id']
    # Exercise actual SQLite history persistence without pretending a fixture
    # assistant response is a successful model invocation (M4 covers that).
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.repos.thread_messages import ThreadMessageRepo
    from octop.infra.history.projection import message_inputs
    databases = list(root.rglob('*.sqlite3')) + list(root.rglob('*.db')) + list(root.rglob('*.sqlite'))
    target = None
    import sqlite3
    for path in databases:
        with sqlite3.connect(path) as conn:
            if conn.execute("SELECT name FROM sqlite_master WHERE name='thread_messages'").fetchone():
                target = path
                break
    assert target, 'Control-plane database missing'
    pool = SqlitePool(target)
    ThreadMessageRepo(pool).replace_all(state['thread'], message_inputs([
        {'role': 'user', 'content': 'M2 fixture question: persistence'},
        {'role': 'assistant', 'content': 'M2 fixture answer: persistence verified'},
    ]))
    pool.close()
    # A downloaded deterministic resource exercises cache bytes; real model
    # weights and offline inference remain explicitly in M5.
    with urlopen('http://127.0.0.1:8088/', timeout=30) as response:
        payload = response.read()
    cache = root / 'acceptance-resource.html'
    cache.write_bytes(payload)
    state['resource_sha256'] = hashlib.sha256(payload).hexdigest()
    record.write_text(json.dumps(state))
    record.chmod(0o600)
else:
    state = json.loads(record.read_text())
token = api('/auth/login', {'username': state['username'], 'password': state['password']})['access_token']
assert api('/auth/me')['username'] == state['username']
prefs = api('/preferences')
assert prefs['timezone'] == 'Asia/Shanghai' and prefs['onboarding_completed']
assert not api('/setup/status')['setup_required']
history = api('/agents/' + state['agent'] + '/threads/' + state['thread'] + '/history')
assert 'M2 fixture question: persistence' in json.dumps(history)
assert 'M2 fixture answer: persistence verified' in json.dumps(history)
assert hashlib.sha256((root / 'acceptance-resource.html').read_bytes()).hexdigest() == state['resource_sha256']
assert json.loads((root / 'config.json').read_text())['database']['driver'] == 'sqlite'
print('PASS account-login preferences config history downloaded-resource-sha256')
