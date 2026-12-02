#!/usr/bin/env python3
"""Create local IPK candidates from owning install recipes; never publish.

This exercises recipe installation/hooks with real opkg. It is deliberately
distinct from the canonical-feed SDK release build and does not produce APKs.
"""
import argparse,hashlib,json,os,pathlib,re,shutil,subprocess,sys
ROOT=pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tools'))
import local_ipk

def stage_recipe(package,recipe,directory,extra=None):
    stub=directory/'sdk';include=stub/'include';include.mkdir(parents=True,exist_ok=True)
    (stub/'rules.mk').write_text('INCLUDE_DIR:='+str(include)+'\nINSTALL_DIR:=mkdir -p\nINSTALL_BIN:=install -m 0755\nINSTALL_DATA:=install -m 0644\nINSTALL_CONF:=install -m 0600\n')
    for name in ('package.mk','meson.mk'):(include/name).write_text('')
    stage=directory/'stage';stage.mkdir(parents=True,exist_ok=True)
    makefile=directory/'stage.mk'
    makefile.write_text('TOPDIR:='+str(stub)+'\ninclude '+str(recipe)+'\n'+''.join(k+':='+str(v)+'\n' for k,v in (extra or {}).items())+'.PHONY: stage\nstage:\n\t$(call Package/'+package+'/install,'+str(stage)+')\n')
    subprocess.run(['make','--no-print-directory','-f',str(makefile),'stage'],cwd=recipe.parent,check=True,stdout=subprocess.DEVNULL)
    return stage

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=pathlib.Path,required=True);parser.add_argument('--arch',choices=['x86_64','aarch64_generic'],required=True);parser.add_argument('--bubblewrap',type=pathlib.Path,required=True);parser.add_argument('--bubblewrap-source',type=pathlib.Path,required=True);parser.add_argument('--po2lmo',type=pathlib.Path,required=True);args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    work=out/'stage-inputs';work.mkdir(exist_ok=True)
    result=[]
    recipe=ROOT/'apps/dsh/dsh/Makefile';text=recipe.read_text()
    version=re.search(r'^PKG_VERSION:=(.+)$',text,re.M).group(1).strip()
    release=int(re.search(r'^PKG_RELEASE:=(\d+)$',text,re.M).group(1))
    stage=stage_recipe('dsh',recipe,work/'dsh')
    hooks={phase:local_ipk.hook(text,'dsh',phase) for phase in ('postinst','prerm')}
    deps=['ca-bundle','linkease-app-entry','lua','luci-lib-jsonc','luci-lib-nixio','curl','tar','jsonfilter','flock','coreutils-timeout','coreutils-stat']
    result.append(local_ipk.ipk(out,'dsh',f'{version}-{release}','all',stage,deps,hooks,['/etc/config/dsh']))
    for package, dependencies in [('dsh-native',[f'dsh (>= {version}-{release})','mise-runtime (>= 0.1.1-4)','bubblewrap (>= 0.13.1-1)','git','git-http','libstdcpp6','libatomic1']),('dsh-docker',[f'dsh (>= {version}-{release})','docker','dockerd'])]:
        dependency_stage=stage_recipe(package,recipe,work/package)
        result.append(local_ipk.ipk(out,package,f'{version}-{release}','all',dependency_stage,dependencies,{'prerm':local_ipk.hook(text,package,'prerm')},[]))
    fixture=out/'upgrade-fixture';fixture.mkdir(exist_ok=True)
    upgrade_fixture=local_ipk.ipk(fixture,'dsh',f'{version}-{release-1}','all',stage,deps,hooks,['/etc/config/dsh'])
    luci=work/'luci/stage';shutil.copytree(ROOT/'apps/dsh/luci-app-dsh/luasrc',luci/'usr/lib/lua/luci',dirs_exist_ok=True)
    postrm=local_ipk.hook((ROOT/'apps/dsh/luci-app-dsh/Makefile').read_text(),'luci-app-dsh','postrm')
    result.append(local_ipk.ipk(out,'luci-app-dsh','1.1.0-2','all',luci,['dsh','luci-compat','luci-lib-taskd','luci-lib-linkeaseauth','linkease-app-entry','lsblk','zoneinfo-asia'],{'postrm':postrm},[]))
    i18n=work/'i18n/stage';locale=i18n/'usr/lib/lua/luci/i18n';locale.mkdir(parents=True,exist_ok=True)
    subprocess.run([str(args.po2lmo.resolve()),str(ROOT/'apps/dsh/luci-app-dsh/po/zh-cn/dsh.po'),str(locale/'dsh.zh-cn.lmo')],check=True)
    result.append(local_ipk.ipk(out,'luci-i18n-dsh-zh-cn','1.1.0-2','all',i18n,['luci-app-dsh'],{},[]))
    install=work/'bwrap/installed';(install/'usr/bin').mkdir(parents=True,exist_ok=True);shutil.copyfile(args.bubblewrap,install/'usr/bin/bwrap')
    bwrap_recipe=ROOT/'apps/kaiplus/bubblewrap/Makefile'
    bstage=stage_recipe('bubblewrap',bwrap_recipe,work/'bwrap',{'PKG_INSTALL_DIR':install,'PKG_BUILD_DIR':args.bubblewrap_source.resolve()})
    result.append(local_ipk.ipk(out,'bubblewrap','0.13.1-1',args.arch,bstage,[],{},[]))
    # Qualify the fixed runtime API as a real dependency instead of pretending
    # the development file overlay was an installed mise-runtime package.
    target='x86_64-linux-musl' if args.arch=='x86_64' else 'aarch64-linux-musl'
    compiler='/projects/workspace-linkease-ubuntu/toolchains/zig/0.15.2/x86_64-linux/zig'
    compiled=work/'mise-runtime/compiled';compiled.mkdir(parents=True,exist_ok=True)
    for source,output in [('exec-user.c','exec-user'),('python-launch.c','python-launch-musl')]:
        subprocess.run([compiler,'cc','-target',target,'-static','-O2','-Wall','-Wextra','-Werror',str(ROOT/'apps/mise/mise-runtime/src'/source),'-o',str(compiled/output)],check=True)
    shutil.copyfile(compiled/'python-launch-musl',compiled/'python-launch-glibc')
    runtime_recipe=ROOT/'apps/mise/mise-runtime/Makefile'
    rstage=stage_recipe('mise-runtime',runtime_recipe,work/'mise-runtime',{'PKG_BUILD_DIR':compiled})
    result.append(local_ipk.ipk(out,'mise-runtime','0.1.1-4',args.arch,rstage,['mise (>= 2026.8.14-r28)','lua','libuci-lua','luci-lib-jsonc','luci-lib-nixio','curl','ca-bundle','tar','xz-utils','zstd','ks-cli','coreutils-stat','libstdcpp6','block-mount'],{},[]))
    mise_arch,mise_sha=('x64','3832f39c325e343f81fe3d92b2447c5d1a5eea1bc85092bb7b6c25806222647e') if args.arch=='x86_64' else ('arm64','06186cfbfe947049b21d58575fb0ea800cc26ed1375f20f4b678cb3a9d679437')
    archive=work/f'mise-{mise_arch}.tar.gz'
    if not archive.exists():subprocess.run(['curl','-fsSL','--retry','2',f'https://github.com/jdx/mise/releases/download/v2026.8.14/mise-v2026.8.14-linux-{mise_arch}-musl.tar.gz','-o',str(archive)],check=True)
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==mise_sha,'Mise source hash differs from owning recipe'
    extracted=work/'mise/source';extracted.mkdir(parents=True,exist_ok=True)
    subprocess.run(['tar','-xzf',str(archive),'-C',str(extracted)],check=True)
    mise_recipe=ROOT/'apps/mise/mise/Makefile'
    mstage=stage_recipe('mise',mise_recipe,work/'mise',{'PKG_BUILD_DIR':extracted/'mise'})
    result.append(local_ipk.ipk(out,'mise','2026.8.14-r29',args.arch,mstage,[],{'postinst':local_ipk.hook(mise_recipe.read_text(),'$(PKG_NAME)','postinst')},['/etc/config/mise']))
    receipt={'schema_version':1,'kind':'local owning-recipe IPK qualification candidate','architecture':args.arch,'sdk_release':False,'apks_built':False,'packages':result,'upgrade_fixture':{'purpose':'Exercise real opkg version-upgrade hooks with an explicitly synthetic predecessor control version; not a historical Native release','package':upgrade_fixture},'input_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (recipe,ROOT/'apps/dsh/luci-app-dsh/Makefile',bwrap_recipe,ROOT/'apps/dsh/app-meta-dsh/Makefile')}}
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt,indent=2))
if __name__=='__main__':main()
