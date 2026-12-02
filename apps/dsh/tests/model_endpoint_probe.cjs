// Small real-provider comparison with no DSH bootstrap, preserving credential secrecy.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
async function main() {
  const started = Date.now();
  const text = fs.readFileSync(path.join(process.env.DSH_HOME, '.env'), 'utf8');
  let key = text.split('\n').find(line => line.startsWith('KOOLCENTER_API_KEY='))?.slice('KOOLCENTER_API_KEY='.length).trim();
  assert(key, 'Private test credential is missing');
  if ((key.startsWith('"') && key.endsWith('"')) || (key.startsWith("'") && key.endsWith("'"))) key = key.slice(1, -1);
  const response = await fetch('https://token.koolcenter.com/v1/chat/completions', {
    method: 'POST', headers: {'Content-Type': 'application/json', Authorization: `Bearer ${key}`},
    body: JSON.stringify({model: 'qwen3.8-flash', messages: [{role: 'user', content: 'Reply with exactly DSH_ENDPOINT_OK.'}], max_tokens: 64, stream: true}),
    signal: AbortSignal.timeout(30000),
  });
  const headerMs = Date.now() - started;
  assert.equal(response.status, 200, `Provider returned HTTP ${response.status}`);
  const reader = response.body.getReader();
  let chunks = 0, firstByteMs, content = '';
  while (true) {
    const {done, value} = await reader.read();
    if (done) break;
    firstByteMs ??= Date.now() - started;
    chunks++;
    content += new TextDecoder().decode(value);
    assert(content.length < 1024 * 1024, 'Unexpectedly large endpoint probe response');
  }
  const payloads = content.split('\n').filter(line => line.startsWith('data: ') && line !== 'data: [DONE]').map(line => JSON.parse(line.slice(6)));
  const answer = payloads.map(value => value.choices?.[0]?.delta?.content || '').join('');
  assert.match(answer, /DSH_ENDPOINT_OK/);
  console.log(JSON.stringify({ok: true, headerMs, firstByteMs, elapsedMs: Date.now() - started, chunks, marker: true}));
}
main().catch(error => { console.error(JSON.stringify({ok: false, name: error.name, code: error.cause?.code, message: error.name === 'AssertionError' ? error.message : 'Endpoint probe failed'})); process.exitCode = 1; });
