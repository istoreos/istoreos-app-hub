const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {chromium}=require(process.env.DSH_TEST_PLAYWRIGHT);
async function main(){
  const host=process.argv[2],base='http://'+host+':13080';
  const key=execFileSync('ssh',['-o','BatchMode=yes','root@'+host,'cat /etc/dsh/admin.key'],{encoding:'utf8'}).trim();
  const browser=await chromium.launch({headless:true,executablePath:process.env.DSH_TEST_CHROMIUM,args:['--no-sandbox']});
  try{
    const page=await browser.newPage();
    const assets=[],websockets=[],documents=[],loginRequests=[];
    page.on('request',request=>{if(new URL(request.url()).pathname==='/_dsh/login')loginRequests.push({origin:request.headers().origin,site:request.headers()['sec-fetch-site'],cookie:!!request.headers().cookie})});
    page.on('response',response=>{if(response.url().startsWith(base+'/assets/'))assets.push(response.status());if(response.request().isNavigationRequest())documents.push([new URL(response.url()).pathname,response.status()])});
    page.on('websocket',socket=>websockets.push(socket.url()));
    assert.equal((await page.goto(base)).status(),401);
    await page.locator('input[name=key]').fill(key);
    await Promise.all([page.waitForURL(base+'/'),page.getByRole('button',{name:'Sign in'}).click()]);
    await page.waitForTimeout(8000);
    assert(assets.length>=3&&assets.every(status=>status===200),'Frontend resources: '+JSON.stringify({assets,documents,loginRequests,title:await page.title()}));
    assert(websockets.some(url=>url.includes('/api/remote.mux')),'Workbench did not open its WebSocket');
    assert(!(await page.content()).includes(key),'Administrator key leaked');
    assert(!page.url().includes('token='),'Launch token leaked');
    console.log(JSON.stringify({host,login:true,assets:assets.length,websocket:true,title:await page.title()}));
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error.message);process.exitCode=1});
