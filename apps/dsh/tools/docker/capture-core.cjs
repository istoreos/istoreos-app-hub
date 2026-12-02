// Consume the official one-use URL internally, exactly as the Native adapter.
const fs=require('node:fs');
const {pathToFileURL}=require('node:url');
const bin=process.argv[2],args=process.argv.slice(3);
const launchFile=process.env.LINKEASE_DSH_LAUNCH_FILE;
process.chdir(process.env.LINKEASE_DSH_WORKSPACE);
const write=process.stdout.write.bind(process.stdout);
process.stdout.write=(chunk,encoding,callback)=>{
  const text=String(chunk),token=text.match(/[?&]token=([A-Za-z0-9_-]+)/)?.[1];
  if(token){
    fs.writeFileSync(launchFile+'.new',JSON.stringify({pid:process.pid,token}),{mode:0o600});
    fs.renameSync(launchFile+'.new',launchFile);
    return write('DSH core ready\n',typeof encoding==='function'?encoding:callback);
  }
  return write(chunk,encoding,callback);
};
process.argv=[process.argv[0],bin,...args];
import(pathToFileURL(bin).href).then(m=>m.runCli()).catch(()=>{console.error('DSH core failed');process.exitCode=1});
