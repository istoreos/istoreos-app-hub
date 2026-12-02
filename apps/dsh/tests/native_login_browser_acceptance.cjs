// Exercise the actual login form with shared browser cookies, never print keys.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {chromium}=require(process.env.DSH_TEST_PLAYWRIGHT);
const host=process.argv[2],scenario=process.argv[3]||'two-tabs';
const base='http://'+host+':'+(process.env.DSH_TEST_PORT||'13080');
function ssh(command){return execFileSync('ssh',['-p',process.env.DSH_TEST_SSH_PORT||'22','-o','BatchMode=yes','root@'+host,command],{encoding:'utf8'}).trim()}
async function main(){
  const key=ssh('cat /etc/dsh/admin.key');
  const browser=await chromium.launch({headless:true,executablePath:process.env.DSH_TEST_CHROMIUM,args:['--no-sandbox']});
  try{
    const context=await browser.newContext();
    if(scenario==='legacy-cookie')await context.addCookies([{name:'dsh_native_'+(process.env.DSH_TEST_PORT||'13080')+'_csrf',value:'old-path-cookie',domain:host,path:'/_dsh/login',httpOnly:true,sameSite:'Strict'}]);
    const page=await context.newPage();assert.equal((await page.goto(base+'/')).status(),401);
    await page.locator('input[name=key]').fill(key);
    let other;
    if(scenario==='two-tabs'){
      other=await context.newPage();assert.equal((await other.goto(base+'/')).status(),401);
      await other.locator('input[name=key]').fill(key);
    }else if(scenario==='favicon'){
      const resource=await context.request.get(base+'/favicon.ico');
      assert.equal(resource.status(),401);
      assert.equal(resource.headers()['set-cookie'],undefined,'Resources must not replace the login cookie');
    }else assert(['single','legacy-cookie'].includes(scenario));
    if(scenario==='legacy-cookie'){
      const cookies=(await context.cookies()).filter(cookie=>cookie.name.endsWith('_csrf'));
      assert.equal(cookies.length,1);assert.equal(cookies[0].path,'/');
    }
    const response=page.waitForResponse(r=>r.url()===base+'/_dsh/login'&&r.request().method()==='POST');
    await page.getByRole('button',{name:'Sign in'}).click();
    const result=await response,request=result.request(),headers=await request.allHeaders();
    const observed={scenario,status:result.status(),origin:headers.origin||null,cookie_sent:!!headers.cookie,site:headers['sec-fetch-site']||null};
    console.log(JSON.stringify(observed));
    assert.equal(result.status(),303,'Correct-key browser login should succeed');
    await page.waitForURL(base+'/');await page.waitForFunction(()=>document.title==='DeepSeek Harness');
    if(other){
      const second=other.waitForResponse(r=>r.url()===base+'/_dsh/login'&&r.request().method()==='POST');
      await other.getByRole('button',{name:'Sign in'}).click();assert.equal((await second).status(),303,'Other open form should still work after the first login');
    }
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error.message);process.exitCode=1});
