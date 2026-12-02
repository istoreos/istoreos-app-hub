// Real HTTP/upgrade handlers with a protocol fixture for the private DSH core.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const http=require('node:http');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {once}=require('node:events');
const {createGateway}=require('../dsh/files/native/gateway.cjs');

test('mounted and direct sessions, CSRF and private core proxy',async()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'dsh-mount-'));
  const launchFile=path.join(dir,'launch.json');
  const token='fixture_private_launch_123456';
  fs.writeFileSync(launchFile,JSON.stringify({token}));
  const core=http.createServer((req,res)=>{
    if(req.url==='/?token='+token){res.writeHead(303,{'set-cookie':'core=owner; Path=/','location':'/'});return res.end()}
    assert.equal(req.headers.cookie,'core=owner');
    assert.equal(req.headers['x-forwarded-host'],undefined);
    if(req.url==='/redirect'){res.writeHead(303,{location:'/index.html'});return res.end()}
    res.writeHead(200,{'content-type':'text/html','set-cookie':'private=never','content-security-policy':"default-src 'self'"});res.end('<base href="./"><script src="./assets/plugin.js"></script>');
  });
  core.on('upgrade',(req,socket)=>{
    assert.equal(req.url,'/api/remote.mux');assert.equal(req.headers.cookie,'core=owner');
    socket.end('HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n');
  });
  core.listen(0,'127.0.0.1');await once(core,'listening');
  const gateway=createGateway({port:0,cookiePort:13080,listenHost:'127.0.0.1',corePort:core.address().port,
    hosts:['router.test:13080'],launchFile},Buffer.from('fixture_administrator_123456'));
  await once(gateway,'listening');
  const port=gateway.address().port;
  const proxy={Host:'127.0.0.1:13080','X-Forwarded-Host':'router.test','X-Forwarded-Proto':'http','X-Forwarded-Prefix':'/apps/dsh'};
  const direct={Host:'router.test:13080'};
  async function request(url='/',headers=proxy,method='GET',body=''){
    return new Promise((resolve,reject)=>{
      const req=http.request({host:'127.0.0.1',port,path:url,headers,method,agent:false},res=>{
        let text='';res.on('data',chunk=>text+=chunk);res.on('end',()=>resolve({status:res.statusCode,headers:res.headers,text}));
      });req.on('error',reject);req.end(body);
    });
  }
  async function ws(headers){
    return new Promise((resolve,reject)=>{
      const req=http.request({host:'127.0.0.1',port,path:'/api/remote.mux',headers:{...headers,Connection:'Upgrade',Upgrade:'websocket'},agent:false});
      req.on('upgrade',(res,socket)=>{socket.destroy();resolve(res.statusCode)});
      req.on('response',res=>{res.resume();resolve(res.statusCode)});req.on('error',reject);req.end();
    });
  }
  try{
    const first=await request();assert.equal(first.status,401);assert(first.text.includes('action="/apps/dsh/_dsh/login"'));
    const csrf=first.text.match(/name="csrf" value="([^"]+)"/)[1];
    const csrfCookie=first.headers['set-cookie'][0].split(';')[0];
    assert(first.headers['set-cookie'][0].includes('Path=/apps/dsh/'));
    const second=await request('/',{...proxy,Cookie:csrfCookie});assert(second.text.includes(csrf));
    const resource=await request('/favicon.ico',{...proxy,Cookie:csrfCookie});assert.equal(resource.status,401);assert.equal(resource.headers['set-cookie'],undefined);
    const loginHeaders={...proxy,Cookie:csrfCookie,Origin:'http://router.test','Content-Type':'application/x-www-form-urlencoded'};
    const body=new URLSearchParams({csrf,key:'fixture_administrator_123456'}).toString();
    assert.equal((await request('/_dsh/login',{...loginHeaders,Origin:'http://evil.test'},'POST',body)).status,403);
    assert.equal((await request('/_dsh/login',{...loginHeaders,Cookie:''},'POST',body)).status,403);
    const login=await request('/_dsh/login',loginHeaders,'POST',body);assert.equal(login.status,303);assert.equal(login.headers.location,'/apps/dsh/');
    assert.equal((await request('/_dsh/login',loginHeaders,'POST',body)).status,303);
    const session=login.headers['set-cookie'][0].split(';')[0];
    const auth={...proxy,Cookie:session};
    const page=await request('/',auth);assert.equal(page.status,200);assert(page.text.includes('./assets/plugin.js'));assert(!page.text.includes(token));assert.equal(page.headers['set-cookie'],undefined);
    assert.equal((await request('/apps/dsh/plugins/',auth)).status,200);
    assert.equal((await request('/redirect',auth)).headers.location,'/apps/dsh/index.html');
    assert.equal(await ws({...auth,Origin:'http://router.test'}),101);
    assert.equal(await ws({...proxy,Origin:'http://router.test'}),401);
    assert.equal(await ws({...auth,Origin:'http://evil.test'}),403);
    assert.equal((await request('/',{...proxy,'X-Forwarded-Host':'evil.test'})).status,403);
    const directPage=await request('/',direct);assert(directPage.text.includes('action="/_dsh/login"'));assert(directPage.headers['set-cookie'][0].includes('Path=/;'));
    assert(!directPage.headers['set-cookie'][0].startsWith(session.split('=')[0]+'='));
    assert.equal((await request('/',{...direct,Cookie:session})).status,401);
    const secure=await request('/',{...proxy,'X-Forwarded-Proto':'https'});assert(secure.headers['set-cookie'][0].includes('; Secure;'));
    const logout=await request('/_dsh/logout',{...auth,Origin:'http://router.test'},'POST');assert.equal(logout.status,303);assert.equal(logout.headers.location,'/apps/dsh/');
  }finally{gateway.stop();core.closeAllConnections();await new Promise(r=>core.close(r));fs.rmSync(dir,{recursive:true,force:true})}
});
