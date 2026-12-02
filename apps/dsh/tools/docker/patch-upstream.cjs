// Small, asserted adaptations to the reviewed enhanced image. Preserve the
// upstream desktop lifecycle and Browser Use; do not fork the DSH frontend.
const fs=require('node:fs'),assert=require('node:assert/strict');
if(process.argv[2]==='advanced'){
  const file='/usr/local/bin/deepseek-harness-entrypoint';
  let text=fs.readFileSync(file,'utf8');
  const relay='if [ "${is_web}" = 1 ]; then\n  node /opt/deepseek-harness/dsh-web-relay.cjs';
  assert(text.includes(relay),'Upstream relay block changed');
  text=text.replace(relay,'if [ "${is_web}" = 1 ] && [ "${LINKEASE_DSH_GATEWAY:-0}" != 1 ]; then\n  node /opt/deepseek-harness/dsh-web-relay.cjs');
  assert(text.includes('/usr/local/bin/dsh "$@" &'));
  text=text.replace('/usr/local/bin/dsh "$@" &','NARB_DISABLE_NATIVE_CACHE=1 node --expose-internals /opt/linkease-dsh/capture-core.cjs /usr/local/lib/node_modules/@deepseek-ai/dsh/lib/bin.js "$@" &');
  assert(text.includes('    6080 127.0.0.1:5900'));
  text=text.replace('    6080 127.0.0.1:5900','    127.0.0.1:6080 127.0.0.1:5900');
  fs.writeFileSync(file,text);
  const client='/opt/deepseek-harness/plugins/dsh-browser-desktop/client.js';
  text=fs.readFileSync(client,'utf8');
  assert(text.includes("fetch('/browser-desktop/state',"),'Upstream desktop state route changed');
  text=text.replace("fetch('/browser-desktop/state',","fetch(new URL('browser-desktop/state', document.baseURI),");
  // Replace the single URL adapter rather than every plugin call site. The
  // versioned noVNC assets and its own relative WebSocket URL remain intact.
  const start=text.indexOf('    function desktopUrl('),end=text.indexOf('\n    }',start);
  assert(start!==-1&&end!==-1,'Upstream desktop URL adapter changed');
  text=text.slice(0,start)+`    function desktopUrl(_port, path) {
      return new URL(path.replace(/^\\//, ''), document.baseURI).href
    }`+text.slice(end+6);
  fs.writeFileSync(client,text);
}
