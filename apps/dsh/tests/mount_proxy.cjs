// Test-only Apps proxy with the same preserved-path and forwarded-origin
// contract as LinkEaseFull and the fallback gateway. Loopback listener only.
const http=require('node:http');
const port=Number(process.argv[2]),target=Number(process.argv[3]);
function headers(req){return {...req.headers,host:'127.0.0.1:'+target,'x-forwarded-host':req.headers.host,'x-forwarded-proto':'http','x-forwarded-prefix':'/apps/dsh'}}
const server=http.createServer((req,res)=>{
  if(req.url==='/apps/dsh'){res.writeHead(307,{location:'/apps/dsh/'});return res.end()}
  const out=http.request({host:'127.0.0.1',port:target,path:req.url,method:req.method,headers:headers(req)},up=>{res.writeHead(up.statusCode,up.headers);up.pipe(res)});
  out.on('error',()=>{res.writeHead(502);res.end()});req.pipe(out);
});
server.on('upgrade',(req,socket,head)=>{
  const out=http.request({host:'127.0.0.1',port:target,path:req.url,headers:headers(req)});
  out.on('upgrade',(response,upstream,initial)=>{
    let line='HTTP/1.1 101 Switching Protocols\r\n';for(const [k,v]of Object.entries(response.headers))line+=k+': '+v+'\r\n';socket.write(line+'\r\n');
    if(initial.length)socket.write(initial);if(head.length)upstream.write(head);
    socket.on('error',()=>upstream.destroy());upstream.on('error',()=>socket.destroy());socket.on('close',()=>upstream.destroy());upstream.on('close',()=>socket.destroy());socket.pipe(upstream).pipe(socket);
  });out.on('response',r=>{r.resume();socket.end('HTTP/1.1 '+r.statusCode+' Rejected\r\nConnection: close\r\n\r\n')});out.on('error',()=>socket.destroy());out.end();
});
server.listen(port,'127.0.0.1');
