"""Exercise real LuCI with an expiring root session minted over authorized SSH."""
import http.client,json,os,secrets,shlex,subprocess,sys
host=sys.argv[1]
ssh_port=os.environ.get('DSH_TEST_SSH_PORT','22')
native_port=int(os.environ.get('DSH_TEST_PORT','13080'))
router_port=int(os.environ.get('DSH_TEST_ROUTER_PORT','80'))
def ssh(command):return subprocess.check_output(['ssh','-p',ssh_port,'-o','BatchMode=yes',f'root@{host}',command],text=True).strip()
def rpc(method,data):
    value=ssh('ubus call session '+method+' '+shlex.quote(json.dumps(data)))
    return json.loads(value) if value else {}
sid=rpc('create',{'timeout':180})['ubus_rpc_session']
def request(path,auth=True):
    conn=http.client.HTTPConnection(host,router_port,timeout=20)
    conn.request('GET',path,headers={'Cookie':'sysauth_http='+sid} if auth else {})
    response=conn.getresponse();result=(response.status,response.getheaders(),response.read());conn.close();return result
try:
    rpc('set',{'ubus_rpc_session':sid,'values':{'username':'root','token':secrets.token_hex(16)}})
    for scope,objects in [('ubus',[['*','*']]),('uci',[['*','read'],['*','write']]),('access-group',[['*','read'],['*','write']])]:rpc('grant',{'ubus_rpc_session':sid,'scope':scope,'objects':objects})
    status,_,body=request('/cgi-bin/luci/admin/services/dsh')
    assert status==200,('management status',status)
    checks=[]
    for name in ('target_backend','native_base_dir','native_install_source','_native_rollback'):
        assert name.encode() in body,name
        checks.append(name)
    assert b'Lua' not in body or b'Stack traceback' not in body,'CBI render error'
    status,headers,_=request('/cgi-bin/luci/admin/services/dsh/open')
    target=next(v for n,v in headers if n.lower()=='location')
    assert status in (302,303) and target==f'http://{host}:{native_port}/'
    checks.append('authenticated_launch')
    _,headers,_=request('/cgi-bin/luci/admin/services/dsh/open',False)
    assert not any(n.lower()=='location' and f':{native_port}/' in v for n,v in headers)
    checks.append('launch_requires_router_auth')
    key=ssh('cat /etc/dsh/admin.key')
    assert key.encode() not in body
    checks.append('key_never_displayed')
    assert ssh('readlink /usr/share/linkease/apps.d/39-dsh.json')=='/usr/share/dsh/dsh-plugin.json'
    checks.append('owning_runtime_registration')
    print(json.dumps({'host':host,'passed':len(checks),'checks':checks}))
finally:rpc('destroy',{'ubus_rpc_session':sid})
