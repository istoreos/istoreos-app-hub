// Root bootstrap holds only SETUID/SETGID/CHOWN. All request handlers, the DSH
// core and the upstream browser processes run with the upstream node identity.
const fs=require('node:fs'),path=require('node:path'),{spawn}=require('node:child_process');
const profile=process.env.LINKEASE_DSH_PROFILE;
if(!['standard','advanced'].includes(profile)||process.getuid()!==0)throw Error('Invalid container bootstrap');
process.setgroups([]);
const uid=1000,gid=1000,home='/home/node',workspace=profile==='advanced'?'/workspace':home;
const launchDir='/tmp/linkease-dsh-launch',privateDir='/tmp/linkease-dsh-private';
fs.mkdirSync(launchDir,{mode:0o700});fs.chownSync(launchDir,uid,gid);
fs.mkdirSync(privateDir,{mode:0o700});
const launchFile=path.join(launchDir,'launch.json');
const hosts=String(process.env.LINKEASE_DSH_TRUSTED_HOSTS||'localhost,127.0.0.1').split(',').filter(Boolean);
if(hosts.some(h=>!/^[A-Za-z0-9.:[\]_-]+$/.test(h)))throw Error('Invalid trusted hosts');
const cookiePort=Number(process.env.LINKEASE_DSH_COOKIE_PORT||13080);
if(!Number.isInteger(cookiePort)||cookiePort<1024||cookiePort>65535)throw Error('Invalid service port');
const config={uid,gid,home,workspace,port:3080,cookiePort,corePort:3081,hosts,launchFile,
  keyFile:'/run/secrets/dsh-admin.key',desktopPort:profile==='advanced'?6080:undefined,
  proxyPeers:String(process.env.LINKEASE_DSH_PROXY_PEERS||'').split(',').filter(Boolean)};
fs.writeFileSync(privateDir+'/config.json',JSON.stringify(config),{mode:0o600});
const env={...process.env,HOME:home,DSH_HOME:home+'/.dsh',SHELL:'/bin/sh',DSH_TELEMETRY_DISABLED:'1',
  LINKEASE_DSH_GATEWAY:'1',LINKEASE_DSH_LAUNCH_FILE:launchFile,LINKEASE_DSH_WORKSPACE:workspace};
const children=[];let stopping=false;
function stop(code=0){
  if(stopping)return;stopping=true;
  for(const child of children)try{process.kill(-child.pid,'SIGTERM')}catch{}
  setTimeout(()=>{for(const child of children)try{process.kill(-child.pid,'SIGKILL')}catch{};process.exit(code)},10000).unref();
  Promise.all(children.map(c=>c.exitCode!==null?Promise.resolve():new Promise(r=>c.once('exit',r)))).then(()=>process.exit(code));
}
function start(command,args,identity){
  const child=spawn(command,args,{env,cwd:'/',stdio:'inherit',detached:true,...identity});children.push(child);
  child.on('error',()=>stop(1));child.on('exit',code=>{if(!stopping)stop(code||1)});return child;
}
start(process.execPath,['/opt/linkease-dsh/gateway.cjs',privateDir+'/config.json']);
const args=['web','--host','127.0.0.1','--port','3081','--no-open','--trusted-host','127.0.0.1:3081'];
if(process.env.LINKEASE_DSH_PUBLIC_URL)args.push('--public-url',process.env.LINKEASE_DSH_PUBLIC_URL);
if(profile==='advanced'){
  args.splice(1,0,'--patch','/opt/deepseek-harness/web.cordis.patch.yml');
  start('/usr/local/bin/deepseek-harness-entrypoint',args,{uid,gid});
}else{
  start(process.execPath,['--expose-internals','/opt/linkease-dsh/capture-core.cjs','/opt/linkease-dsh/standard/node_modules/@deepseek-ai/dsh/lib/bin.js',...args],{uid,gid});
}
process.on('SIGTERM',()=>stop());process.on('SIGINT',()=>stop());
