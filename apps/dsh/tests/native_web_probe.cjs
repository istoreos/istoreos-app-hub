// Probe official DSH's origin-root HTTP and WebSocket contract without exposing its token/cookie.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

async function main() {
  const [base, portText] = process.argv.slice(2);
  const port = Number(portText);
  assert(base && Number.isInteger(port) && port > 1024 && port < 65536);
  const origin = `http://127.0.0.1:${port}`;
  let launchToken;
  const internal = path.join(base,'data/.dsh/native-launch.json');
  if(fs.existsSync(internal))launchToken=JSON.parse(fs.readFileSync(internal,'utf8')).token;
  else{
    const log = fs.readFileSync(path.join(base, 'log/web.log'), 'utf8');
    const candidates = [...log.matchAll(/https?:\/\/[^\s\x1b]+/g)].map(match => match[0]);
    const launch = candidates.map(value => { try { return new URL(value); } catch { return null; } }).find(value => value?.searchParams.has('token'));
    launchToken=launch?.searchParams.get('token');
  }
  assert(launchToken, 'DSH launch URL is not ready');
  const unauthenticated = await fetch(origin, {redirect: 'manual'});
  assert.equal(unauthenticated.status, 401);
  const exchange = await fetch(`${origin}/?token=${encodeURIComponent(launchToken)}`, {redirect: 'manual'});
  assert.equal(exchange.status, 303);
  const cookie = exchange.headers.getSetCookie().map(value => value.split(';')[0]).join('; ');
  assert(cookie, 'Token exchange must issue a cookie');
  const root = await fetch(origin, {headers: {cookie}});
  assert.equal(root.status, 200);
  const html = await root.text();
  const urls = [...html.matchAll(/<(?:script|link|img)\b[^>]*>/gi)]
    .map(match => /(?:src|href)=["']([^"']+)["']/.exec(match[0]))
    .filter(Boolean).map(match => new URL(match[1].replaceAll('&amp;', '&'), origin))
    .filter(url => url.origin === origin && url.pathname !== '/');
  const unique = [...new Set(urls.map(url => url.href))];
  assert(unique.length >= 3, 'Expected built frontend artifacts');
  for (const url of unique) {
    const response = await fetch(url, {headers: {cookie}});
    assert.equal(response.status, 200, `Frontend asset failed: ${new URL(url).pathname}`);
    await response.arrayBuffer();
  }
  const websocket = await new Promise((resolve, reject) => {
    const request = http.request(`${origin}/api/remote.mux`, {headers: {
      Cookie: cookie, Origin: origin, Connection: 'Upgrade', Upgrade: 'websocket',
      'Sec-WebSocket-Version': '13', 'Sec-WebSocket-Key': 'dGhlIHNhbXBsZSBub25jZQ==',
    }});
    request.setTimeout(5000, () => request.destroy(new Error('WebSocket upgrade timeout')));
    request.on('upgrade', (response, socket) => { socket.destroy(); resolve(response.statusCode); });
    request.on('response', response => { response.resume(); resolve(response.statusCode); });
    request.on('error', reject);
    request.end();
  });
  assert.equal(websocket, 101);
  console.log(JSON.stringify({schema_version: 1, ok: true, unauthenticated: unauthenticated.status,
    exchange: exchange.status, root: root.status, assets: unique.length, websocket, port}));
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
