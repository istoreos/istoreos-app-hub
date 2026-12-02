// Receive a temporary provider env on stdin. Report counts, never file contents.
const fs=require('node:fs'),path=require('node:path');
const input=fs.readFileSync(0,'utf8');
const key=input.split('\n').find(line=>line.startsWith('KOOLCENTER_API_KEY='))?.slice(19).replace(/^['"]|['"]$/g,'');
if(!key||key.length<10)throw new Error('Missing test credential input');
let checked=0,found=0;
function visit(root){
  if(!fs.existsSync(root))return;
  const stat=fs.lstatSync(root);
  if(stat.isSymbolicLink())return;
  if(stat.isDirectory()){for(const name of fs.readdirSync(root))visit(path.join(root,name));return}
  if(!stat.isFile())return;
  checked++;
  const fd=fs.openSync(root,'r'),buffer=Buffer.alloc(1048576);let previous=Buffer.alloc(0),size;
  try{while((size=fs.readSync(fd,buffer))>0){const data=Buffer.concat([previous,buffer.subarray(0,size)]);if(data.includes(Buffer.from(key))){found++;break}previous=data.subarray(Math.max(0,data.length-key.length+1))}}
  finally{fs.closeSync(fd)}
}
for(const root of process.argv.slice(2))visit(root);
console.log(JSON.stringify({files_checked:checked,remaining_fixture_credentials:found}));
if(found)process.exitCode=1;
