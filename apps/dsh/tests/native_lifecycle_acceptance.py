"""Root SSH lifecycle tests on an already installed, dedicated Native fixture."""
import http.client,json,re,socket,subprocess,sys,time,urllib.parse
host=sys.argv[1]
def ssh(command,stdin=None):
    return subprocess.check_output(["ssh","-o","BatchMode=yes",f"root@{host}",command],input=stdin,text=True).strip()
def instances():return json.loads(ssh("ubus call service list '{\"name\":\"dsh-native\"}'")).get('dsh-native',{}).get('instances',{})
def wait_ready():
    for _ in range(50):
        if ssh("/usr/libexec/istorec/dsh-native.sh health >/dev/null && echo ready || true")=="ready":return
        time.sleep(1)
    raise AssertionError('Service failed to become ready')
def request(path='/',method='GET',headers=None,body=None):
    conn=http.client.HTTPConnection(host,13080,timeout=5);conn.request(method,path,body,headers or {})
    response=conn.getresponse();result=(response.status,response.getheaders(),response.read());conn.close();return result
def login(key):
    _,headers,body=request();csrf=re.search(rb'name="csrf" value="([^"]+)"',body)[1].decode()
    cookie=next(v.split(';')[0] for n,v in headers if n.lower()=='set-cookie')
    status,headers,_=request('/_dsh/login','POST',{'Origin':f'http://{host}:13080','Cookie':cookie,'Content-Type':'application/x-www-form-urlencoded'},urllib.parse.urlencode({'csrf':csrf,'key':key}))
    assert status==303
    return next(v.split(';')[0] for n,v in headers if n.lower()=='set-cookie' and '_csrf=' not in v)
checks=[]
wait_ready();before=instances()
try:
    with socket.create_connection((host,13081),timeout=2):
        raise AssertionError('Core accepts LAN connections')
except OSError:pass
checks.append('core_loopback_only')
for name in ('core','gateway'):
    pid=before[name]['pid'];status=ssh(f"cat /proc/{pid}/status")
    assert re.search(r'Uid:\s+0\s',status) is None
    assert re.search(r'Gid:\s+0\s',status) is None
checks.append('both_instances_nonroot')
base=ssh("uci -q get 'dsh.@main[0].native_base_dir'")
deny=ssh(f"lua /usr/share/dsh/native/runtime.lua run '{base}/current/runtime.json' '{base}/data' '{base}/workspace' --shell -c 'test ! -r /etc/dsh/admin.key && test ! -w /usr/share/dsh/native/gateway.cjs && echo denied'")
assert deny=='denied';checks.append('key_and_program_protected')
key=ssh('cat /etc/dsh/admin.key');old_cookie=login(key)
# Never print or store the replacement in local evidence.
try:
    ssh("umask 077; head -c 32 /dev/urandom | sha256sum | cut -d' ' -f1 | tr -d '\\n' >/etc/dsh/admin.key.new; mv /etc/dsh/admin.key.new /etc/dsh/admin.key; /etc/init.d/dsh-native restart")
    wait_ready();assert request(headers={'Cookie':old_cookie})[0]==401
    new_key=ssh('cat /etc/dsh/admin.key');new_cookie=login(new_key)
    assert request(headers={'Cookie':new_cookie})[0]==200
    checks.append('rotation_revokes_old_cookie')
finally:
    ssh('umask 077; cat >/etc/dsh/admin.key.new; mv /etc/dsh/admin.key.new /etc/dsh/admin.key; /etc/init.d/dsh-native restart',key)
wait_ready()
# A detached child represents a PTY shell surviving a SIGKILL of the core.
child=ssh(f"lua /usr/share/dsh/native/runtime.lua run '{base}/current/runtime.json' '{base}/data' '{base}/workspace' --shell -c 'setsid sleep 600 >/dev/null 2>&1 & echo $!' ")
core=instances()['core']['pid'];gateway=instances()['gateway']['pid']
ssh(f'kill -KILL {core}')
time.sleep(7);wait_ready()
assert instances()['core']['pid']!=core
assert instances()['gateway']['pid']==gateway
assert ssh(f"test ! -e /proc/{int(child)} && echo cleaned || true")=='cleaned'
checks.append('core_sigkill_respawn_reaps_detached_child')
ssh('/etc/init.d/dsh-native stop')
uid=ssh('id -u dsh')
remaining=ssh(f"for f in /proc/[0-9]*/status; do awk '/^Uid:/ {{if ($2=={uid})print FILENAME}}' \"$f\" 2>/dev/null; done")
assert not remaining;checks.append('stop_reaps_all_application_processes')
# The start path executes only the pinned local SDK and existing application.
ssh('DOCKER_HOST=unix:///var/run/dsh-absent-test.sock http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 /etc/init.d/dsh-native start')
wait_ready();checks.append('offline_restart_no_installer')
print(json.dumps({'schema_version':1,'host':host,'passed':len(checks),'checks':checks}))
