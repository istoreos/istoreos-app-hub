const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {chromium}=require(process.env.DSH_TEST_PLAYWRIGHT);
const base=process.env.DSH_TEST_BASE,workspace=process.env.DSH_TEST_WORKSPACE;
const profile=process.env.DSH_TEST_PROFILE||'standard';
async function main(){
  const browser=await chromium.launch({headless:true,executablePath:process.env.DSH_TEST_CHROMIUM,args:['--no-sandbox']});
  const bad=[],errors=[],sockets=[];let stage='login',page,desktopFrames=0;
  try{
    const context=await browser.newContext();page=await context.newPage();
    page.on('response',r=>{if(r.status()>=400&&!r.url().endsWith('/apps/dsh/'))bad.push({path:new URL(r.url()).pathname,status:r.status()})});
    page.on('pageerror',()=>errors.push('pageerror'));
    page.on('websocket',socket=>{sockets.push(new URL(socket.url()).pathname);if(new URL(socket.url()).pathname.includes('/novnc-'))socket.on('framereceived',()=>desktopFrames++)});
    assert.equal((await page.goto(base)).status(),401);
    const key=process.env.DSH_TEST_KEY_HOST?execFileSync('ssh',['-o','BatchMode=yes',process.env.DSH_TEST_KEY_HOST,'cat /etc/dsh/admin.key'],{encoding:'utf8',stdio:['ignore','pipe','ignore']}).trim():'fixture_administrator_123456';
    await page.locator('input[name=key]').fill(key);
    stage='login-submit';
    await page.getByRole('button',{name:'Sign in'}).click();
    stage='shell-title';
    await page.waitForFunction(()=>document.title==='DeepSeek Harness');
    await page.waitForTimeout(8000);
    const welcome=page.getByRole('button',{name:'Continue',exact:true});if(await welcome.count())await welcome.click();
    stage='workspace';const choose=page.getByRole('button',{name:'Choose workspace',exact:true});await choose.waitFor();
    const chosen=(await choose.textContent()).trim();
    if(/choose workspace/i.test(chosen)||!chosen.includes(workspace.split('/').pop())){
      await choose.click();
      const add=page.getByText('Add workspace…',{exact:true});if(await add.count())await add.click();
      await page.getByRole('button',{name:'Edit path',exact:true}).click();
      const entry=page.getByRole('textbox',{name:'Edit path',exact:true});await entry.fill(workspace);await entry.press('Enter');
      await page.getByRole('button',{name:'Open',exact:true}).click();
    }
    if(process.env.DSH_TEST_MODEL==='1'){
      stage='model';assert(/Qwen 3\.8 Flash|qwen3\.8-flash/.test(await page.getByRole('button',{name:/^Select model/}).getAttribute('aria-label')));
      const composer=page.locator('[contenteditable=true]');
      await composer.fill('Do not use tools. Reply only with the concatenation of DSH_UNIFIED_ and READY.');await composer.press('Enter');
      await page.waitForFunction(()=>document.body.innerText.includes('DSH_UNIFIED_READY'),{},{timeout:180000});
      await page.getByRole('button',{name:'Stop generating',exact:true}).waitFor({state:'hidden',timeout:180000});
    }
    stage='terminal';
    if(!await page.getByRole('button',{name:/^New terminal/}).count())await page.getByRole('button',{name:'Open right sidebar',exact:true}).click();
    await page.getByRole('button',{name:/^New terminal/}).click();
    const terminal=page.getByRole('textbox',{name:'Terminal',exact:true});await terminal.waitFor();await terminal.focus();
    const marker='DSH_UNIFIED_'+Date.now();
    await terminal.pressSequentially("printf 'DSH_UNIFIED_PTY\\n'; printf '"+marker+"\\n' > unified-browser-file.txt; stty size > unified-browser-size-before.txt");await terminal.press('Enter');
    await page.waitForTimeout(2000);
    let terminalVerified=false,resized=false;
    if(process.env.DSH_TEST_VERIFY_HOST){
      const quote=value=>"'"+value.replaceAll("'","'\\''")+"'";
      const read=file=>execFileSync('ssh',['-o','BatchMode=yes',process.env.DSH_TEST_VERIFY_HOST,'cat '+quote(process.env.DSH_TEST_HOST_WORKSPACE+'/'+file)],{encoding:'utf8',stdio:['ignore','pipe','ignore']}).trim();
      assert.equal(read('unified-browser-file.txt'),marker);terminalVerified=true;
      const before=read('unified-browser-size-before.txt');await page.setViewportSize({width:1600,height:1000});await page.waitForTimeout(1500);
      await terminal.pressSequentially('stty size > unified-browser-size-after.txt');await terminal.press('Enter');await page.waitForTimeout(1500);
      assert.notEqual(read('unified-browser-size-after.txt'),before);resized=true;
    }
    await terminal.pressSequentially('exit');await terminal.press('Enter');
    if(profile==='advanced'){
      stage='browser-desktop';await page.getByRole('button',{name:/Browser desktop|Open browser desktop/}).first().click();
      const frame=page.locator('iframe[src*="novnc-"]');
      await frame.first().waitFor();const source=await frame.first().getAttribute('src');
      assert(new URL(source,base).pathname.startsWith('/apps/dsh/novnc-'),'Browser desktop escaped the mount');
      await page.frameLocator('iframe[src*="novnc-"]').locator('html.noVNC_connected').waitFor({state:'attached',timeout:30000});
      assert(!bad.some(x=>x.path.includes('novnc-')),'noVNC resource request failed');
      assert(desktopFrames>0,'noVNC did not receive desktop WebSocket frames');
    }
    assert.equal(new URL(page.url()).pathname,new URL(base).pathname);assert(!new URL(page.url()).searchParams.has('token'));assert.deepEqual(errors,[]);assert.deepEqual(bad,[]);
    console.log(JSON.stringify({profile,base_path:'/apps/dsh/',login:true,plugin_resources:true,model:process.env.DSH_TEST_MODEL==='1',terminal_file_verified:terminalVerified,terminal_resize:resized,terminal_exit_sent:true,desktop:profile==='advanced',desktop_frames:desktopFrames}));
  }catch(error){console.error(JSON.stringify({stage,bad,errors,sockets,frames:page?await Promise.all(page.frames().slice(1).map(async f=>({path:new URL(f.url()).pathname,text:(await f.locator('body').innerText()).slice(0,300)}))):[],failure:error.name,message:error.message.slice(0,800)}));process.exitCode=1}
  finally{await browser.close()}
}
main();
