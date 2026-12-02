import json,os,subprocess,sys,time
host=sys.argv[1]
def ssh(command):
    return subprocess.run(['ssh','-p',os.environ.get('DSH_TEST_SSH_PORT','22'),'-o','BatchMode=yes','-o','ConnectTimeout=3',f'root@{host}',command],capture_output=True,text=True,timeout=15)
before=ssh('cat /proc/sys/kernel/random/boot_id').stdout.strip()
assert before
assert ssh("base=$(uci -q get 'dsh.@main[0].native_base_dir'); work=$(uci -q get 'dsh.@main[0].workspace_path'); work=${work:-$base/workspace}; printf 'M3-reboot-data' >\"$base/data/m3-reboot-marker\"; printf 'M3-reboot-workspace' >\"$work/m3-reboot-marker\"; chown dsh:dsh \"$base/data/m3-reboot-marker\" \"$work/m3-reboot-marker\"; sync").returncode==0
ssh('reboot')
after=''
for _ in range(120):
    time.sleep(2)
    result=ssh('cat /proc/sys/kernel/random/boot_id')
    after=result.stdout.strip()
    if result.returncode==0 and after and after!=before:break
else:raise AssertionError('Device did not reboot/reconnect')
for _ in range(90):
    if ssh('/usr/libexec/istorec/dsh-native.sh health >/dev/null').returncode==0:break
    time.sleep(2)
else:raise AssertionError('Native did not recover on boot')
assert ssh("base=$(uci -q get 'dsh.@main[0].native_base_dir'); work=$(uci -q get 'dsh.@main[0].workspace_path'); work=${work:-$base/workspace}; test \"$(cat \"$base/data/m3-reboot-marker\")\" = M3-reboot-data && test \"$(cat \"$work/m3-reboot-marker\")\" = M3-reboot-workspace && test ! -e \"$base/data/.env\" && test ! -e \"$base/data/.dsh/.env\"").returncode==0
print(json.dumps({'host':host,'reboot':True,'different_boot_id':after!=before,'auto_start_healthy':True,'data_and_workspace_persisted':True,'temporary_credentials_removed':True}))
