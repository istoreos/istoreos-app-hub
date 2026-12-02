const assert=require('node:assert/strict'),crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
const {chromium}=require(process.env.DSH_TEST_PLAYWRIGHT);
const host=process.argv[2],router='http://'+host+(process.env.DSH_TEST_ROUTER_PORT?':'+process.env.DSH_TEST_ROUTER_PORT:''),base=process.env.DSH_TEST_BASE||'http://'+host+':'+(process.env.DSH_TEST_PORT||'13080');
const diagnostics=[],sensitive=[];
function ssh(command){return execFileSync('ssh',['-p',process.env.DSH_TEST_SSH_PORT||'22','-o','BatchMode=yes','root@'+host,command],{encoding:'utf8'}).trim()}
function rpc(method,value){const data=ssh('ubus call session '+method+" '"+JSON.stringify(value).replaceAll("'","'\\''")+"'");return data?JSON.parse(data):{}}
async function main(){
  const sid=rpc('create',{timeout:300}).ubus_rpc_session;
  let browser,page;
  try{
    rpc('set',{ubus_rpc_session:sid,values:{username:'root',token:crypto.randomBytes(16).toString('hex')}});
    for(const scope of ['ubus','uci','access-group'])rpc('grant',{ubus_rpc_session:sid,scope,objects:[['*','*'],['*','read'],['*','write']]});
    browser=await chromium.launch({headless:true,executablePath:process.env.DSH_TEST_CHROMIUM,args:['--no-sandbox']});
    const context=await browser.newContext();
    await context.addCookies([{name:'sysauth_http',value:sid,url:router,httpOnly:true,sameSite:'Lax'}]);
    const management=await context.newPage();
    management.on('console',message=>{if(message.text().includes('frame-ancestors'))diagnostics.push({frame_policy_error:true})});
    management.on('response',response=>{if(response.url().startsWith(base)&&response.request().isNavigationRequest())diagnostics.push({path:new URL(response.url()).pathname,status:response.status()})});
    management.on('request',request=>{if(request.url()===base+'/_dsh/login')diagnostics.push({origin:request.headers().origin})});
    assert.equal((await management.goto(router+'/cgi-bin/luci/admin/services/dsh')).status(),200);
    await management.locator('.dsh-open').waitFor();
    await management.evaluate(url=>{const frame=document.createElement('iframe');frame.id='dsh-test-frame';frame.src=url;document.body.append(frame)},base+'/');
    const desktop=management.frameLocator('#dsh-test-frame');
    await desktop.locator('input[name=key]').waitFor({timeout:5000});
    const adminKey=ssh('cat /etc/dsh/admin.key');sensitive.push(adminKey);
    await desktop.locator('input[name=key]').fill(adminKey);
    await desktop.getByRole('button',{name:'Sign in'}).click();
    const desktopFrame=await(await management.$('#dsh-test-frame')).contentFrame();
    try{await desktopFrame.waitForFunction(()=>document.title==='DeepSeek Harness',{},{timeout:15000})}
    catch(error){diagnostics.push({frames:await Promise.all(management.frames().map(async frame=>({url:frame.url().split('?')[0],state:await frame.evaluate(()=>({title:document.title,ready:document.readyState,text:document.body?.innerText.slice(0,150)})).catch(()=>null)})))});throw error}
    const popup=context.waitForEvent('page');await management.locator('.dsh-open').click();
    page=await popup;await page.waitForLoadState();
    assert.equal(page.url(),base+'/');
    if(await page.locator('input[name=key]').count()){
      await page.locator('input[name=key]').fill(ssh('cat /etc/dsh/admin.key'));
      await page.getByRole('button',{name:'Sign in'}).click();
    }
    await page.waitForTimeout(8000);
    assert.equal(await page.title(),'DeepSeek Harness');
    if(await page.getByRole('button',{name:'Continue',exact:true}).count())await page.getByRole('button',{name:'Continue',exact:true}).click();
    await page.waitForTimeout(2000);
    const addKey=page.getByRole('button',{name:'Add API Key',exact:true});
    const prompt=await addKey.waitFor({state:'visible',timeout:8000}).then(()=>true,()=>false);
    if(prompt){await addKey.click();const later=page.getByRole('button',{name:'Configure later',exact:true});await later.waitFor();await later.click()}
    await page.waitForTimeout(1000);
    const workspace=ssh("uci -q get 'dsh.@main[0].workspace_path'");
    const workspaceButton=page.getByRole('button',{name:'Choose workspace',exact:true});
    if(!(await workspaceButton.textContent()).includes(workspace.split('/').pop())){
      await workspaceButton.click();
      await page.getByRole('button',{name:'Edit path',exact:true}).click();
      await page.getByRole('textbox',{name:'Edit path',exact:true}).fill(workspace);
      await page.getByRole('textbox',{name:'Edit path',exact:true}).press('Enter');
      await page.getByRole('button',{name:'Open',exact:true}).click();
    }
    const composer=page.locator('[contenteditable=true]');
    const marker='DSH_M4_BROWSER_'+crypto.randomBytes(6).toString('hex');
    await composer.fill('Use bash to write exactly '+marker+' followed by a newline to m4-browser-model.txt in the current workspace. Read it back with bash. Only after both tools succeed, reply with the concatenation of DSH_M4_ and BROWSER_OK.');
    await composer.press('Enter');
    const deadline=Date.now()+180000;
    while(ssh('cat '+workspace+'/m4-browser-model.txt 2>/dev/null || true')!==marker){
      assert(Date.now()<deadline,'Model did not write the requested workspace file');
      await page.waitForTimeout(1500);
    }
    await page.waitForFunction(()=>document.body.innerText.includes('DSH_M4_BROWSER_OK'),{},{timeout:180000});
    await page.getByRole('button',{name:'Stop generating',exact:true}).waitFor({state:'hidden',timeout:180000});
    assert.equal(ssh('cat '+workspace+'/m4-browser-model.txt'),marker);
    diagnostics.push({model_file:true});
    if(!await page.getByRole('button',{name:/^New terminal/}).count())await page.getByRole('button',{name:'Open right sidebar',exact:true}).click();
    await page.getByRole('button',{name:/^New terminal/}).click();
    const terminal=page.getByRole('textbox',{name:'Terminal',exact:true});
    await terminal.waitFor();await terminal.focus();
    await terminal.pressSequentially("printf 'DSH_M4_UI_TERMINAL\\n' > m4-browser-terminal.txt; stty size > m4-browser-terminal-size.txt");
    await terminal.press('Enter');
    const terminalDeadline=Date.now()+15000;
    while(ssh('cat '+workspace+'/m4-browser-terminal.txt 2>/dev/null || true')!=='DSH_M4_UI_TERMINAL'){
      assert(Date.now()<terminalDeadline,'Browser terminal input failed');await page.waitForTimeout(500);
    }
    const size=ssh('cat '+workspace+'/m4-browser-terminal-size.txt');
    let resized=size;
    for(const height of [1000,600,1200]){
      await page.setViewportSize({width:1600,height});await page.waitForTimeout(2000);
      const after='m4-browser-terminal-size-'+crypto.randomBytes(4).toString('hex')+'.txt';
      await terminal.pressSequentially('stty size > '+after);await terminal.press('Enter');
      const deadline=Date.now()+10000;
      do{await page.waitForTimeout(500);resized=ssh('cat '+workspace+'/'+after+' 2>/dev/null || true')}while(!resized&&Date.now()<deadline);
      assert(resized,'Terminal resize probe did not complete');
      if(resized!==size)break;
    }
    assert.notEqual(resized,size,'Browser terminal did not resize');
    await terminal.pressSequentially('exit');await terminal.press('Enter');
    await page.waitForTimeout(1500);
    assert(!(await page.content()).includes(adminKey));
    console.log(JSON.stringify({host,luci_launch:true,device_iframe_login:true,model_file_tools:true,model_completed:true,terminal_input:true,terminal_resize:{before:size,after:resized},terminal_exit_sent:true,administrator_key_not_in_page:true}));
  }catch(error){if(page)diagnostics.push({page_text:(await page.locator('body').innerText()).slice(-3500)});throw error}
  finally{if(browser)await browser.close();rpc('destroy',{ubus_rpc_session:sid})}
}
main().catch(error=>{let message=error.message;for(const value of sensitive)message=message.replaceAll(value,'[redacted]');console.error(message);console.error(JSON.stringify(diagnostics));process.exitCode=1});
