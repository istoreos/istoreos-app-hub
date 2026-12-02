// Temporary qualification transport for a router whose external registry leg
// is unavailable. SSH tunnels expose this loopback listener to that router's
// loopback only. No Docker configuration, credentials or repository are changed.
const http=require('node:http'),{Readable}=require('node:stream');
let token;
async function ticket(){
  const response=await fetch('https://auth.docker.io/token?service=registry.docker.io&scope=repository:linkease/dsh:pull');
  if(!response.ok)throw Error('Anonymous registry authentication failed');token=(await response.json()).token;
}
http.createServer(async(req,res)=>{
  try{
    if(req.url==='/v2/'||req.url==='/v2'){res.writeHead(200,{'Docker-Distribution-Api-Version':'registry/2.0','Content-Type':'application/json'});return res.end('{}')}
    if(!['GET','HEAD'].includes(req.method)||!/^\/v2\/linkease\/dsh\/(manifests|blobs)\/[A-Za-z0-9._:-]+$/.test(req.url)){res.writeHead(404);return res.end()}
    if(!token)await ticket();
    const send=()=>fetch('https://registry-1.docker.io'+req.url,{method:req.method,headers:{authorization:'Bearer '+token,accept:req.headers.accept||'*/*',...(req.headers.range?{range:req.headers.range}:{})},signal:AbortSignal.timeout(900000)});
    let response=await send();
    if(response.status===401){await response.body?.cancel();await ticket();response=await send()}
    const headers=Object.fromEntries(response.headers);delete headers['transfer-encoding'];
    if(headers['content-encoding']&&req.method!=='HEAD'){
      const data=Buffer.from(await response.arrayBuffer());delete headers['content-encoding'];headers['content-length']=data.length;
      res.writeHead(response.status,headers);return res.end(data);
    }
    res.writeHead(response.status,headers);
    if(response.body){const body=Readable.fromWeb(response.body);body.on('error',()=>res.destroy());body.pipe(res)}else res.end();
  }catch{if(!res.headersSent)res.writeHead(502);res.end()}
}).listen(Number(process.argv[2]),'127.0.0.1');
