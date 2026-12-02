// Run with the installed candidate's fixed Node, as its non-root application user.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {spawnSync, execFileSync} = require('node:child_process');
const {createRequire} = require('node:module');
const {pathToFileURL} = require('node:url');

async function main() {
  const [app, workspace, privateDirectory, outside] = process.argv.slice(2);
  assert(app && workspace && privateDirectory && outside, 'app workspace private-directory outside-directory required');
  const req = createRequire(path.join(app, 'package.json'));
  const load = name => import(pathToFileURL(req.resolve(name)).href);
  const results = {};
  async function check(name, fn) {
    try { results[name] = {ok: true, detail: await fn()}; }
    catch (error) { results[name] = {ok: false, code: error.code, message: error.message}; }
  }
  await check('identity', () => {
    assert(process.getuid() > 0);
    assert.equal(process.version, 'v24.22.1');
    assert.equal(process.report.getReport().header.glibcVersionRuntime, '2.39');
    assert.equal(req('@deepseek-ai/dsh/package.json').version, '0.2.2-rc.5');
    return {uid: process.getuid(), gid: process.getgid(), arch: process.arch, node: process.version};
  });
  await check('workspace', () => {
    const file = path.join(workspace, 'native-probe.txt');
    fs.writeFileSync(file, 'workspace-ok\n', {mode: 0o600});
    assert.equal(fs.readFileSync(file, 'utf8'), 'workspace-ok\n');
    fs.unlinkSync(file);
  });
  await check('private-read-denied', () => {
    assert.throws(() => fs.readdirSync(privateDirectory), e => ['EACCES', 'EPERM'].includes(e.code));
    assert.throws(() => fs.readFileSync('/etc/shadow'), e => ['EACCES', 'EPERM'].includes(e.code));
  });
  await check('sqlite', () => {
    const {DatabaseSync} = require('node:sqlite');
    const db = new DatabaseSync(':memory:');
    try { assert.equal(db.prepare('select 42 as answer').get().answer, 42); }
    finally { db.close(); }
  });
  await check('koffi', () => { req('koffi'); });
  await check('sharp', async () => {
    const data = await req('sharp')({create: {width: 2, height: 2, channels: 4, background: '#336699ff'}}).png().toBuffer();
    assert(data.length > 0);
  });
  await check('ripgrep', () => execFileSync(req('@vscode/ripgrep').rgPath, ['--version'], {encoding: 'utf8'}).split('\n')[0]);
  await check('shell-and-git', () => {
    assert.equal(execFileSync('/bin/sh', ['-c', 'printf shell-ok'], {encoding: 'utf8'}), 'shell-ok');
    return execFileSync('git', ['--version'], {encoding: 'utf8'}).trim();
  });
  await check('flock', async () => {
    const module = await load('@deepseek-ai/node-addon-system/flock');
    const file = path.join(workspace, 'native-probe.lock');
    const fd = fs.openSync(file, 'w', 0o600);
    try { await module.tryLockExclusive(fd); }
    finally { fs.closeSync(fd); fs.unlinkSync(file); }
  });
  await check('pty-input-resize-exit', () => new Promise((resolve, reject) => {
    const terminal = req('node-pty').spawn('/bin/sh', ['-c', 'read line; stty size; printf "INPUT=%s\\n" "$line"'], {
      name: 'xterm-256color', cols: 80, rows: 24, cwd: workspace, env: process.env,
    });
    let output = '';
    const timer = setTimeout(() => { terminal.kill(); reject(new Error('PTY timeout')); }, 10000);
    terminal.onData(data => { output += data; });
    terminal.onExit(({exitCode}) => {
      clearTimeout(timer);
      try { assert.equal(exitCode, 0); assert.match(output, /37 101/); assert.match(output, /INPUT=DSH_NATIVE_PTY/); resolve({input: true, resize: true, exit: exitCode}); }
      catch (error) { reject(error); }
    });
    terminal.resize(101, 37);
    terminal.write('DSH_NATIVE_PTY\n');
  }));
  await check('subprocess-module', async () => { await load('@deepseek-ai/dsh-subprocess-local'); });
  await check('dsh-sandbox', async () => {
    const {Context} = await load('@deepseek-ai/cordis');
    const {LocalSandboxProvider} = await load('@deepseek-ai/dsh-sandbox-local');
    const ctx = new Context();
    const provider = new LocalSandboxProvider(ctx, LocalSandboxProvider.Config({}));
    try {
      const confined = await provider.confine(['/bin/sh', '-c', 'printf sandbox-ok > "$1"; if printf forbidden > "$2" 2>/dev/null; then exit 9; fi', 'probe', path.join(workspace, 'sandbox-ok'), path.join(outside, 'must-not-exist')], {mode: 'workspace-write', workspaceRoot: workspace});
      assert.equal(confined.enforcement, 'full');
      const child = spawnSync(confined.argv[0], confined.argv.slice(1), {encoding: 'utf8', timeout: 10000});
      assert.equal(child.status, 0, child.error?.message || child.stderr);
      assert.equal(fs.readFileSync(path.join(workspace, 'sandbox-ok'), 'utf8'), 'sandbox-ok');
      assert(!fs.existsSync(path.join(outside, 'must-not-exist')));
      fs.unlinkSync(path.join(workspace, 'sandbox-ok'));
      return {runner: path.basename(confined.argv[0]), enforcement: confined.enforcement, outsideWriteDenied: true};
    } finally { await ctx.fiber.dispose(); }
  });
  console.log(JSON.stringify({schema_version: 1, results}, null, 2));
  if (Object.values(results).some(result => !result.ok)) process.exitCode = 1;
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
