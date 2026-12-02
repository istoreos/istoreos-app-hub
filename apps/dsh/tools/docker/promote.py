#!/usr/bin/env python3
"""Qualify public image readback, publish multiarch tags, then write the policy.

Requires real per-architecture browser receipts. It never publishes OpenWrt
packages or changes a running deployment. Registry reads are anonymous.
"""
import argparse,hashlib,json,pathlib,subprocess,urllib.request
HERE=pathlib.Path(__file__).resolve().parent
APP=HERE.parents[1]
def main():
    p=argparse.ArgumentParser();p.add_argument('--builder',required=True);p.add_argument('--evidence',type=pathlib.Path,required=True);p.add_argument('--release',required=True);a=p.parse_args()
    receipts={};artifacts={};contexts=set()
    for arch in ['amd64','arm64']:
        browser_use=json.loads((a.evidence/f'{arch}-browser-use.json').read_text())
        assert browser_use.get('real_model')is True and browser_use.get('browser_navigated_to_fixture')is True,f'{arch} Browser Use acceptance incomplete'
    for profile in ['standard','advanced']:
        artifacts[profile]={}
        for arch in ['amd64','arm64']:
            gate=json.loads((a.evidence/f'{arch}-{profile}-browser.json').read_text())
            assert all(gate.get(k)is True for k in ['login','plugin_resources','model','terminal_file_verified','terminal_resize','terminal_exit_sent']),f'{profile}/{arch} acceptance incomplete'
            if profile=='advanced':assert gate.get('desktop')is True and gate.get('desktop_frames',0)>0
            receipt=json.loads((a.evidence/f'{arch}-{profile}-build.json').read_text());contexts.add(receipt['context_sha256'])
            assert receipt['published_candidate']is True and a.release in receipt['tag']
            receipts[profile,arch]=receipt
    assert len(contexts)==1,'Architectures were built from different inputs'
    token=json.load(urllib.request.urlopen('https://auth.docker.io/token?service=registry.docker.io&scope=repository:linkease/dsh:pull',timeout=30))['token']
    def read(route):
        req=urllib.request.Request('https://registry-1.docker.io/v2/linkease/dsh/'+route,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'})
        return urllib.request.urlopen(req,timeout=60).read()
    for (profile,arch),receipt in receipts.items():
        meta=receipt['metadata'];digest=meta['containerimage.digest'];raw=read('manifests/'+digest)
        assert 'sha256:'+hashlib.sha256(raw).hexdigest()==digest
        manifest=json.loads(raw);config=read('blobs/'+manifest['config']['digest'])
        assert 'sha256:'+hashlib.sha256(config).hexdigest()==meta['containerimage.config.digest']
        identity=json.loads(config);assert identity['os']=='linux'and identity['architecture']==arch
        artifacts[profile][arch]={'reference':'linkease/dsh@'+digest,'tag':receipt['tag'],
            'config_id':manifest['config']['digest'],'upstream':receipt['base'],'qualified':True}
    tags={}
    for profile in artifacts:
        version=json.loads((HERE/'upstream.json').read_text())[profile]['dsh']
        tag=f'linkease/dsh:{version}-{profile}-{a.release}'
        command=['docker','buildx','imagetools','create','--tag',tag,*[artifacts[profile][arch]['reference']for arch in ['amd64','arm64']]]
        import shlex
        subprocess.run(['ssh',a.builder,shlex.join(command)],check=True)
        raw=read('manifests/'+tag.split(':',1)[1]);index=json.loads(raw)
        actual={m['platform']['architecture']:m['digest']for m in index['manifests']if m['platform']['os']=='linux'}
        assert actual=={arch:artifacts[profile][arch]['reference'].split('@')[1]for arch in ['amd64','arm64']}
        tags[profile]={'tag':tag,'digest':'sha256:'+hashlib.sha256(raw).hexdigest()}
    policy={'schema_version':1,'release':a.release,'build_context_sha256':contexts.pop(),'artifacts':artifacts,'multiarch':tags}
    (APP/'dsh/files/docker-policy.json').write_text(json.dumps(policy,indent=2)+'\n')
    (a.evidence/'publication.json').write_text(json.dumps({'anonymous_readback':True,**policy},indent=2)+'\n')
    print(json.dumps({'published':tags,'anonymous_readback':True,'platforms':['amd64','arm64']}))
if __name__=='__main__':main()
