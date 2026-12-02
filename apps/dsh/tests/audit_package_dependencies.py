"""Audit installed runtime dependencies, including opkg virtual providers.

An aggregate opkg install can leave unresolved packages after an earlier
download failure; its final exit code alone is not qualification evidence.
"""
import collections,json,os,re,shlex,subprocess,sys
host=sys.argv[1]
ssh=['ssh','-p',os.environ.get('DSH_TEST_SSH_PORT','22'),'-o','BatchMode=yes',f'root@{host}']
status=subprocess.check_output(ssh+['cat /usr/lib/opkg/status'],text=True)
packages={};providers={}
for paragraph in status.split('\n\n'):
    fields={}
    for line in paragraph.splitlines():
        if line and not line[0].isspace() and ':' in line:
            key,value=line.split(':',1);fields[key]=value.strip()
    if fields.get('Status','').split()[-1:]!=['installed']:continue
    name=fields['Package'];packages[name]=fields;providers[name]=name
    for item in fields.get('Provides','').split(','):
        alias=item.strip().split(' ',1)[0].split('=',1)[0]
        if alias:providers[alias]=name
pending=collections.deque(sys.argv[2:] or ['dsh','luci-app-dsh','luci-i18n-dsh-zh-cn','mise-runtime','mise','bubblewrap'])
seen=set();missing=[];constraints=[]
while pending:
    name=pending.popleft();actual=providers.get(name)
    if not actual:missing.append(name);continue
    if actual in seen:continue
    seen.add(actual);record=packages[actual]
    for dependency in record.get('Depends','').split(','):
        dependency=dependency.strip()
        if not dependency:continue
        found=False
        for alternative in dependency.split('|'):
            match=re.fullmatch(r'\s*([^\s(]+)\s*(?:\((>=|<=|=|>|<)\s*([^)]*)\))?\s*',alternative)
            if not match:raise AssertionError('Unsupported dependency syntax: '+dependency)
            dep,operator,version=match.groups();resolved=providers.get(dep)
            if not resolved:continue
            found=True;pending.append(dep)
            if operator:constraints.append((actual,dep,packages[resolved]['Version'],operator,version.strip()))
            break
        if not found:missing.append(actual+': '+dependency)
assert not missing,'Missing installed dependencies: '+', '.join(missing)
commands=[]
for index,(_,_,installed,operator,required) in enumerate(constraints):
    commands.append('opkg compare-versions '+shlex.quote(installed)+' '+shlex.quote(operator)+' '+shlex.quote(required)+' || { echo constraint-'+str(index)+'-failed; exit 1; }')
if commands:subprocess.run(ssh+['sh -s'],input='\n'.join(commands)+'\n',text=True,check=True)
docker=sorted(seen.intersection({'docker','dockerd','docker-deps'}))
if os.environ.get('DSH_TEST_FORBID_DOCKER')=='1':assert not docker,'Native dependency closure still requires Docker'
print(json.dumps({'host':host,'packages_checked':len(seen),'version_constraints_checked':len(constraints),'docker_dependencies':docker,'missing':[],'passed':True}))
