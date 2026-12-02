const assert=require('node:assert/strict'),crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
const {chromium}=require(process.env.DSH_TEST_PLAYWRIGHT);
const host=process.argv[2],router='http://'+host+':'+(process.env.DSH_TEST_ROUTER_PORT||'80');
function ssh(command){return execFileSync('ssh',['-p',process.env.DSH_TEST_SSH_PORT||'22','-o','BatchMode=yes','root@'+host,command],{encoding:'utf8'}).trim()}
function rpc(method,value){const data=ssh('ubus call session '+method+" '"+JSON.stringify(value).replaceAll("'","'\\''")+"'");return data?JSON.parse(data):{}}
async function main(){
  const expected=ssh('base=$(uci -q get dsh.@main[0].native_base_dir); test ! -e "$base/data/.dsh/.env" && readlink "$base/previous"');
  assert(expected);
  const sid=rpc('create',{timeout:300}).ubus_rpc_session;let browser;
  try{
    rpc('set',{ubus_rpc_session:sid,values:{username:'root',token:crypto.randomBytes(16).toString('hex')}});
    for(const scope of ['ubus','uci','access-group'])rpc('grant',{ubus_rpc_session:sid,scope,objects:[['*','*'],['*','read'],['*','write']]});
    browser=await chromium.launch({headless:true,executablePath:process.env.DSH_TEST_CHROMIUM,args:['--no-sandbox']});
    const context=await browser.newContext();await context.addCookies([{name:'sysauth_http',value:sid,url:router,httpOnly:true,sameSite:'Lax'}]);
    const page=await context.newPage();assert.equal((await page.goto(router+'/cgi-bin/luci/admin/services/dsh')).status(),200);
    await page.getByRole('link',{name:/^(Runtime|运行环境)$/}).click();
    await page.locator('input[name$="._native_rollback"]').click();
    const deadline=Date.now()+120000;let restored=false;
    while(Date.now()<deadline){
      restored=ssh('base=$(uci -q get dsh.@main[0].native_base_dir); if test ! -e /etc/dsh/backend-transaction && /usr/libexec/istorec/dsh.sh health >/dev/null 2>&1; then readlink "$base/current"; fi')===expected;
      if(restored)break;await page.waitForTimeout(1000);
    }
    assert(restored,'Clicking Native rollback did not restore the previous healthy release');
    assert.equal(ssh('base=$(uci -q get dsh.@main[0].native_base_dir); work=$(uci -q get dsh.@main[0].workspace_path); cat "$base/data/m4-ui-rollback"'),'before-ui-rollback');
    assert.equal(ssh('work=$(uci -q get dsh.@main[0].workspace_path); cat "$work/m4-ui-rollback"'),'before-ui-rollback');
    const status=JSON.parse(ssh('/etc/init.d/tasks task_status dsh'));
    assert(JSON.stringify(status.command).includes('dsh.sh rollback'));
    console.log(JSON.stringify({host,real_button_click:true,task_queue_command:true,previous_program_restored:true,data_and_workspace_restored:true,healthy:true}));
  }finally{if(browser)await browser.close();rpc('destroy',{ubus_rpc_session:sid})}
}
main().catch(error=>{console.error(error.message);process.exitCode=1});
