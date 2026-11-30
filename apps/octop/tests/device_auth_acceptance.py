"""M4 native setup/auth/ACL acceptance, inside a fresh dedicated container.

No provider or IM is mocked. Those gates remain pending without real material.
Private conversation projections are explicitly labelled persistence fixtures.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

assert os.environ.get('OCTOP_ACCEPTANCE') == 'M4'
root = Path('/data/.octop')
record = root / '.acceptance-auth.json'
checks = {}

def mark(name):
    checks[name] = 'PASS'
    print('CHECK: ' + name, file=sys.stderr, flush=True)


def call(path, body=None, token=None, method=None, expected=(200, 201, 204), headers=None, raw_response=False):
    values = {'Content-Type': 'application/json', **(headers or {})}
    if token:
        values['Authorization'] = 'Bearer ' + token
    request = Request('http://127.0.0.1:8088/api' + path,
                      data=body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None,
                      headers=values, method=method)
    try:
        response = urlopen(request, timeout=90)
    except HTTPError as error:
        response = error
    raw = response.read()
    assert response.code in expected, 'Unexpected HTTP ' + str(response.code) + ' for ' + path.split('?')[0]
    try:
        data = json.loads(raw) if raw else None
    except (ValueError, UnicodeDecodeError):
        data = None
    return (raw if raw_response else data), response.headers


def denied(path, body=None, token=None, method=None, headers=None):
    return call(path, body, token, method, (401, 403, 404, 410), headers)[0]


def login(account):
    value, _ = call('/auth/login', {key: account[key] for key in ('username', 'password')})
    return value['access_token']


def save(state):
    record.write_text(json.dumps(state))
    record.chmod(0o600)


if sys.argv[1] == 'seed':
    assert not record.exists(), 'Fresh M4 fixture required'
    status, _ = call('/setup/status')
    assert status['setup_required'] and status['wizard_password_required'] and not status['database_bound']
    denied('/setup/begin', {})
    denied('/setup/verify-password', {'password': 'definitely-not-the-wizard-password'})
    denied('/setup/database', {'driver': 'sqlite'})
    from octop.infra.setup.password_file import read_password
    password = read_password(root)
    wizard, _ = call('/setup/verify-password', {'password': password})
    wizard_token = wizard['wizard_token']
    call('/setup/database', {'driver': 'sqlite'}, wizard_token)
    denied('/setup/initial-admin', {'username': 'unauthorized', 'password': secrets.token_urlsafe(28)})
    state = {'admin': {'username': 'octop_m4_admin', 'password': secrets.token_urlsafe(28)}, 'users': []}
    save(state)
    admin, _ = call('/setup/initial-admin', {**state['admin'], 'locale': 'en'}, wizard_token)
    token = admin['access_token']
    call('/setup/finish', {}, token)
    call('/preferences', {'onboarding_completed': True, 'timezone': 'Asia/Shanghai'}, token, 'PATCH')
    assert not call('/setup/status')[0]['setup_required']
    mark('wizard_wrong_and_missing_token_rejected_correct_setup_succeeds')
    # The upstream permanent wizard file must never reopen a completed setup.
    denied('/setup/verify-password', {'password': password})
    denied('/setup/begin', {})
    denied('/setup/initial-admin', {'username': 'second_admin', 'password': secrets.token_urlsafe(28)}, wizard_token)
    denied('/setup/database', {'driver': 'sqlite'}, wizard_token)
    mark('setup_closed_after_initialization')
    denied('/auth/login', {'username': state['admin']['username'], 'password': 'wrong-account-password'})
    assert call('/auth/me', token=token)[0]['username'] == state['admin']['username']
    denied('/auth/change-password', {'old_password': 'incorrect', 'new_password': secrets.token_urlsafe(28)}, token)
    old_password, old_token = state['admin']['password'], token
    state['admin']['password'] = secrets.token_urlsafe(28)
    save(state)
    _, headers = call('/auth/change-password', {'old_password': old_password, 'new_password': state['admin']['password']}, token)
    assert headers.get('X-Octop-Access-Token')
    denied('/auth/me', token=old_token)
    denied('/auth/login', {'username': state['admin']['username'], 'password': old_password})
    token = login(state['admin'])
    call('/auth/logout', {}, token)
    denied('/auth/me')
    # Native logout audits and clears the browser token; existing JWTs are
    # stateless. Do not invent server-side revocation absent from upstream.
    state['native_logout_revokes_jwt'] = False
    mark('login_bad_password_change_password_old_token_invalid_logout_api')
else:
    state = json.loads(record.read_text())

if sys.argv[1] in ('seed', 'seed-users'):
    token = login(state['admin'])
    # The dedicated bind mounts isolate this instance from the host. Native
    # resource ACLs are independent of the unsupported container user-root
    # policy. Never treat these checks as OS isolation between login accounts.
    for name in ('alice', 'bob'):
        username = 'octop_m4_' + name
        account = next((item for item in state['users'] if item['username'] == username), None)
        if account is None:
            account = {'username': username, 'password': secrets.token_urlsafe(28)}
            state['users'].append(account)
            save(state)
        workspace = '/workspace/m4-' + name
        Path(workspace).mkdir(mode=0o700, exist_ok=True)
        sample = Path(workspace, 'private.txt')
        if not sample.exists():
            sample.write_text('PRIVATE M4 FILE ' + name + '\n')
        if 'id' not in account:
            users, _ = call('/users', token=token)
            user = next((item for item in users if item['username'] == username), None)
            if user is None:
                user, _ = call('/users', {**{key: account[key] for key in ('username', 'password')},
                    'role': 'user', 'create_default_expert': False}, token)
            account['id'] = user['id']
            save(state)
        user_token = login(account)
        if 'agent' not in account:
            agents, _ = call('/agents', token=user_token)
            agent_name = 'M4 Private ' + name
            agent = next((item for item in agents if item['name'] == agent_name), None)
            if agent is None:
                agent, _ = call('/agents', {'name': agent_name, 'visibility': 'owner',
                    'config': {'workspace_dir': workspace,
                               'backend': {'type': 'local_shell', 'root_dir': workspace}}}, user_token)
            account['agent'] = agent['agent_id']
            save(state)
        if 'thread' not in account:
            thread, _ = call('/agents/' + account['agent'] + '/threads', {}, user_token)
            account['thread'] = thread['thread_id']
        account['fixture_text'] = 'PRIVATE M4 HISTORY ' + name
        account['file_sha256'] = hashlib.sha256(sample.read_bytes()).hexdigest()
        account['workspace'] = workspace
        save(state)
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.repos.thread_messages import ThreadMessageRepo
    from octop.infra.history.projection import message_inputs
    target = None
    for path in list(root.rglob('*.sqlite3')) + list(root.rglob('*.db')) + list(root.rglob('*.sqlite')):
        with sqlite3.connect(path) as connection:
            if connection.execute("SELECT name FROM sqlite_master WHERE name='thread_messages'").fetchone():
                target = path
                break
    assert target
    pool = SqlitePool(target)
    for account in state['users']:
        ThreadMessageRepo(pool).replace_all(account['thread'], message_inputs([
            {'role': 'user', 'content': account['fixture_text']},
            {'role': 'assistant', 'content': 'Explicit M4 persistence fixture, not a model response.'}]))
    pool.close()
    save(state)
    mark('two_regular_users_private_agents_and_explicit_history_fixtures_created')

admin_token = login(state['admin'])
assert not call('/setup/status')[0]['setup_required']
for path in ('/auth/me', '/agents', '/admin/providers'):
    call(path, expected=(401,403))
admin_agents, _ = call('/agents', token=admin_token)
admin_agent = admin_agents[0]['agent_id']
call('/agents/' + admin_agent + '/workspace/file?path=private.txt', expected=(401,403))
multipart = b'--octoptest\r\nContent-Disposition: form-data; name="file"; filename="private.txt"\r\nContent-Type: text/plain\r\n\r\nfixture\r\n--octoptest--\r\n'
call('/agents/' + admin_agent + '/upload', multipart, expected=(401,403),
     headers={'Content-Type': 'multipart/form-data; boundary=octoptest'})
for path in ('/notifications/ws', '/agents/' + admin_agent + '/chat/ws'):
    call(path, expected=(401,403), headers={'Connection': 'Upgrade', 'Upgrade': 'websocket',
                         'Sec-WebSocket-Version': '13', 'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ=='})
mark('anonymous_protected_api_and_websocket_rejected')
if sys.argv[1] == 'auth-check':
    from octop.infra.setup.password_file import read_password
    password = read_password(root)
    denied('/setup/verify-password', {'password': password})
    denied('/auth/login', {'username': state['admin']['username'], 'password': password})
    assert call('/preferences', token=admin_token)[0]['timezone'] == 'Asia/Shanghai'
    mark('changed_account_and_preferences_persist_wizard_record_not_login_password')
    print(json.dumps({'status':'PASS', 'checks':checks, 'real_provider':'NOT TESTED', 'real_im':'NOT TESTED'}))
    raise SystemExit(0)
assert len(state['users']) == 2, 'Two-user fixture must be seeded first'
for account, other in zip(state['users'], reversed(state['users'])):
    token = login(account)
    assert call('/auth/me', token=token)[0]['username'] == account['username']
    denied('/admin/providers', token=token)
    denied('/users', token=token)
    agents, _ = call('/agents', token=token)
    assert account['agent'] in [agent['agent_id'] for agent in agents]
    assert other['agent'] not in [agent['agent_id'] for agent in agents]
    prefix = '/agents/' + account['agent']
    call(prefix + '/session', {'thread_id': account['thread']}, token, 'PATCH')
    threads, _ = call(prefix + '/threads', token=token)
    assert any(thread['thread_id'] == account['thread'] and thread['is_active'] for thread in threads)
    history, _ = call(prefix + '/threads/' + account['thread'] + '/history', token=token)
    assert account['fixture_text'] in json.dumps(history)
    content, _ = call(prefix + '/workspace/file?path=private.txt', token=token)
    assert hashlib.sha256(content['content'].encode()).hexdigest() == account['file_sha256']
    downloaded, _ = call(prefix + '/workspace/download?path=private.txt', token=token, raw_response=True)
    assert hashlib.sha256(downloaded).hexdigest() == account['file_sha256']
    agent, _ = call(prefix, token=token)
    assert agent['config']['workspace_dir'] == account['workspace']
    denied(prefix + '/workspace/file?path=../private.txt', token=token)
    denied(prefix + '/workspace/file?path=' + quote(str(record)), token=token)
    denied(prefix + '/threads/' + other['thread'] + '/history', token=token)
    denied(prefix + '/threads?as_user=' + str(other['id']), token=token)
    other_prefix = '/agents/' + other['agent']
    denied(other_prefix, token=token)
    denied(other_prefix + '/threads/' + other['thread'] + '/history', token=token)
    denied(other_prefix + '/workspace/file?path=private.txt', token=token)
    denied(other_prefix + '/workspace/download?path=private.txt', token=token)
    denied(other_prefix + '/threads', {}, token)
    denied(other_prefix + '/workspace/file?path=private.txt', {'content': 'unauthorized'}, token, 'PUT')
    denied(other_prefix + '/upload', multipart, token, headers={'Content-Type': 'multipart/form-data; boundary=octoptest'})
    denied(prefix + '/workspace/file?path=private.txt')
mark('native_api_private_agents_history_files_permissions_enforced')
mark('existing_private_threads_rebound_and_history_readable')
mark('accounts_preferences_and_fixture_bytes_readable')
print(json.dumps({'status': 'PASS', 'checks': checks,
                  'native_logout_revokes_jwt': False,
                  'real_provider': 'NOT TESTED', 'real_im': 'NOT TESTED',
                  'os_isolation_between_accounts': 'NOT CLAIMED'}))
