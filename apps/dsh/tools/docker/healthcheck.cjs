async function main(){
  if(process.getuid()===0){process.setgroups([]);process.setgid(1000);process.setuid(1000)}
  const response=await fetch('http://127.0.0.1:3080/');
  if(response.status!==401)throw Error('Gateway unhealthy');
  const fs=require('node:fs');
  const launch=JSON.parse(fs.readFileSync('/tmp/linkease-dsh-launch/launch.json'));
  if(!/^[A-Za-z0-9_-]{16,512}$/.test(launch.token))throw Error('Core not ready');
  if(process.env.LINKEASE_DSH_PROFILE==='advanced'){
    for(const url of ['http://127.0.0.1:6080/vnc.html','http://127.0.0.1:9222/json/version'])if(!(await fetch(url)).ok)throw Error('Browser unhealthy');
  }
}
main().catch(()=>{process.exitCode=1});
