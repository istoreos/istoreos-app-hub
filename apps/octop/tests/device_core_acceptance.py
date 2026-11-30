"""Native real-provider acceptance on the dedicated M4 integration dataset.

CONFIG is delivered over stdin, never argv. No response text or credentials are
printed; output contains only assertions, counts and test-file checksums.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

assert os.environ.get('OCTOP_ACCEPTANCE') == 'M4'
root = Path('/data/.octop')
auth = json.loads((root / '.acceptance-auth.json').read_text())
record = root / '.acceptance-real.json'
checks = {}
token = None


def mark(name):
    checks[name] = 'PASS'
    print('CHECK: ' + name, file=sys.stderr, flush=True)


def api(path, body=None, method=None, expected=(200, 201, 204)):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    try:
        response = urlopen(Request('http://127.0.0.1:8088/api' + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers, method=method), timeout=120)
    except HTTPError as error:
        response = error
    raw = response.read()
    assert response.code in expected, 'Unexpected HTTP ' + str(response.code) + ' for ' + path.split('?')[0]
    return json.loads(raw) if raw else None


def save(state):
    record.write_text(json.dumps(state))
    record.chmod(0o600)


def turn(agent, thread, text):
    from websockets.sync.client import connect
    types, chunks, errors = [], [], []
    started = time.monotonic()
    uri = 'ws://127.0.0.1:8088/api/agents/' + agent + '/chat/ws?token=' + quote(token)
    with connect(uri, proxy=None, open_timeout=20, max_size=16 * 1024 * 1024) as socket:
        socket.send(json.dumps({'type': 'user_turn', 'thread_id': thread, 'text': text,
            'reasoning_mode': 'disabled', 'conversation_mode': 'craft',
            'hitl_policy': {'mode': 'allow_all'}}))
        while time.monotonic() - started < 180:
            frame = json.loads(socket.recv(timeout=max(1, 180 - (time.monotonic() - started))))
            kind = frame.get('type')
            types.append(kind)
            if kind == 'token':
                chunks.append(str(frame.get('content') or ''))
            if kind == 'error':
                errors.append(frame.get('error_code') or 'native_stream_error')
            if kind == 'hitl_required':
                raise AssertionError('Unexpected approval pause in authorized fixture workspace')
            if kind == 'done':
                break
        else:
            raise AssertionError('Real model turn exceeded bounded budget')
    assert not errors, 'Real model stream failed: ' + ','.join(errors)
    assert 'done' in types and 'token' in types, 'Model turn did not stream text and finish'
    return ''.join(chunks), {'token_frames': types.count('token'),
        'tool_call_frames': types.count('tool_call') + types.count('tool_call_chunk'),
        'tool_result_frames': types.count('tool_result'), 'seconds': round(time.monotonic() - started, 2)}


token = api('/auth/login', {key: auth['admin'][key] for key in ('username', 'password')})['access_token']
if CONFIG['phase'] == 'run':
    provider = CONFIG['provider']
    name = 'octop-kaiplus-acceptance'
    existing = next((item for item in api('/admin/providers') if item['name'] == name), None)
    body = {'name': name, 'kind': 'openai', 'base_url': provider['base_url'],
        'api_key': provider['api_key'], 'models': [{'id': provider['model'], 'name': provider['model'], 'enabled': True}],
        'note': 'Authorized integration test using read-only KaiPlus provider configuration.'}
    if existing:
        api('/admin/providers/' + str(existing['id']), {key: value for key, value in body.items() if key != 'name'}, 'PATCH')
    else:
        api('/admin/providers', body)
    api('/providers/active-model', {'provider_name': name, 'model': provider['model']}, 'PUT')
    mark('real_provider_configured_without_logging_credentials')
    if record.exists():
        state = json.loads(record.read_text())
    else:
        workspace = '/workspace/m4-real-model'
        Path(workspace).mkdir(mode=0o700, exist_ok=True)
        agent = api('/agents', {'name': 'M4 Real Model', 'visibility': 'owner',
            'default_model': name + '/' + provider['model'],
            'system_prompt': 'You are a concise integration test assistant. Use tools when asked. Operate only in your configured workspace.',
            'config': {'workspace_dir': workspace, 'backend': {'type': 'local_shell', 'root_dir': workspace}}})
        state = {'agent': agent['agent_id'], 'workspace': workspace,
            'context_marker': 'OCTOP_CTX_' + secrets.token_hex(6), 'model': provider['model']}
        state['thread'] = api('/agents/' + state['agent'] + '/threads', {})['thread_id']
        save(state)
    prefix = '/agents/' + state['agent']
    if api(prefix + '/status')['state'] != 'running':
        api(prefix + '/start', {})
    for attempt in range(45):
        if api(prefix + '/status')['state'] == 'running':
            break
        time.sleep(2)
    else:
        raise AssertionError('Real model Agent did not start')
    first, first_metrics = turn(state['agent'], state['thread'],
        'Remember the exact marker ' + state['context_marker'] + '. Reply with only that marker. Do not use tools.')
    assert state['context_marker'] in first, 'Initial real model response did not contain requested marker'
    follow, follow_metrics = turn(state['agent'], state['thread'],
        'What is the exact marker from my previous message? Reply only with that marker. Do not use tools.')
    assert state['context_marker'] in follow, 'Real model continuation did not retain context'
    state['chat_metrics'] = [first_metrics, follow_metrics]
    save(state)
    mark('real_native_streaming_chat_and_context_continuation')
    sample = Path(state['workspace'], 'input.txt')
    sample.write_text('octop integration 37\n')
    output = Path(state['workspace'], 'result.txt')
    output.unlink(missing_ok=True)
    _, state['workspace_metrics'] = turn(state['agent'], state['thread'],
        'Your filesystem tools use a virtual root mapped to your workspace. Use the exact tool path '
        '/input.txt to read the input, convert its text to uppercase, and write the result using the exact '
        'tool path /result.txt. These are virtual paths; do not prepend the physical workspace directory. '
        'Actually execute the tools, then verify /result.txt by reading it.')
    save(state)
    assert output.exists() and output.read_text().strip() == 'OCTOP INTEGRATION 37', 'Agent did not produce exact workspace output'
    state['input_sha256'] = hashlib.sha256(sample.read_bytes()).hexdigest()
    state['output_sha256'] = hashlib.sha256(output.read_bytes()).hexdigest()
    save(state)
    mark('real_agent_reads_sample_and_writes_verified_output')
else:
    state = json.loads(record.read_text())

prefix = '/agents/' + state['agent']
history = api(prefix + '/threads/' + state['thread'] + '/history')
assert state['context_marker'] in json.dumps(history)
assert hashlib.sha256(Path(state['workspace'], 'input.txt').read_bytes()).hexdigest() == state['input_sha256']
assert hashlib.sha256(Path(state['workspace'], 'result.txt').read_bytes()).hexdigest() == state['output_sha256']
assert api(prefix)['config']['workspace_dir'] == state['workspace']
assert not api('/setup/status')['setup_required']
mark('real_history_configuration_and_workspace_checksums_readable')
print(json.dumps({'status': 'PASS', 'checks': checks, 'model': state['model'],
    'chat_metrics': state['chat_metrics'], 'workspace_metrics': state['workspace_metrics'],
    'output_sha256': state['output_sha256'], 'im': 'OUT OF SCOPE BY USER'}))
