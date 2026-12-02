"""Match candidate IPK payload/hooks to source and optionally installed files."""
import hashlib,io,json,os,pathlib,shlex,subprocess,sys,tarfile
ROOT=pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
import local_ipk
folder=pathlib.Path(sys.argv[1]);host=sys.argv[2] if len(sys.argv)>2 else None
runtime_packages=list(folder.glob('dsh_*_all.ipk'))
assert len(runtime_packages)==1,'Select a candidate directory containing one runtime version'
mapping={}
for source in (ROOT/'apps/dsh/dsh/files').iterdir():
    target={'dsh.config':'etc/config/dsh','dsh.init':'etc/init.d/dsh','dsh-native.init':'etc/init.d/dsh-native','dsh-native.defaults':'etc/uci-defaults/99-dsh-native','logo.svg':'usr/share/dsh/www/logo.svg'}
    name=source.name
    if source.is_dir():
        for child in source.iterdir():mapping['usr/share/dsh/native/'+child.name]=child
    else:mapping[target.get(name,('usr/libexec/istorec/' if name.endswith('.sh') else 'usr/share/dsh/')+name)]=source
for source in (ROOT/'apps/dsh/luci-app-dsh/luasrc').rglob('*'):
    if source.is_file():mapping['usr/lib/lua/luci/'+str(source.relative_to(ROOT/'apps/dsh/luci-app-dsh/luasrc'))]=source
hashes={};checks=0;packages=[]
luci_packages=list(folder.glob('luci-app-dsh_*_all.ipk'))
assert len(luci_packages)==1,'Select one LuCI candidate version'
for name in (runtime_packages[0].name,luci_packages[0].name):
    package=folder/name;packages.append({'name':name,'sha256':local_ipk.sha(package)})
    with tarfile.open(package) as outer:
        with tarfile.open(fileobj=io.BytesIO(outer.extractfile('./data.tar.gz').read())) as data:
            for member in data.getmembers():
                target=member.name.removeprefix('./')
                if member.isfile() and target in mapping:
                    content=data.extractfile(member).read();assert content==mapping[target].read_bytes(),target
                    hashes['/'+target]=hashlib.sha256(content).hexdigest();checks+=1
        if name.startswith('dsh_'):
            with tarfile.open(fileobj=io.BytesIO(outer.extractfile('./control.tar.gz').read())) as control:
                for phase in ('postinst','prerm'):
                    assert control.extractfile('./'+phase).read().decode()==local_ipk.hook((ROOT/'apps/dsh/dsh/Makefile').read_text(),'dsh',phase)
assert set(hashes)=={'/'+name for name in mapping},'Source file missing from candidate payload'
if host:
    ssh=['ssh','-p',os.environ.get('DSH_TEST_SSH_PORT','22'),'-o','BatchMode=yes','root@'+host]
    expected={p:h for p,h in hashes.items() if p not in ['/etc/config/dsh','/usr/share/dsh/dsh-plugin.json']}
    output=subprocess.check_output(ssh+['sha256sum '+' '.join(map(shlex.quote,expected))],text=True)
    actual={line.split(None,1)[1].strip():line.split()[0] for line in output.splitlines()}
    assert actual==expected,'Installed candidate differs'
    # Registration is reconciled in place to the active image capability.
    manifest=json.loads(subprocess.check_output(ssh+['cat /usr/share/dsh/dsh-plugin.json'],text=True))
    source=json.loads((ROOT/'apps/dsh/dsh/files/dsh-plugin.json').read_text())
    assert {k:v for k,v in manifest.items()if k!='backend'}=={k:v for k,v in source.items()if k!='backend'},'Installed app identity differs'
    if 'backend'in manifest:assert manifest['backend']==source['backend'],'Installed route capability differs'
print(json.dumps({'source_files_matched':checks,'maintainer_hooks_matched':2,'installed_files_matched':len(expected) if host else None,'host':host,'packages':packages,'passed':True}))
