#!/usr/bin/env python3
"""Build immutable per-architecture LinkEase candidates on the authorized builder.

Only explicitly named source files enter the context; credentials remain in the
builder's existing Docker configuration. Published candidates still need the
browser/architecture acceptance gate before a plugin may select their digest.
"""
import argparse,hashlib,json,pathlib,re,shlex,subprocess,tarfile,tempfile
HERE=pathlib.Path(__file__).resolve().parent
APP=HERE.parents[1]
def run(args,**kw):return subprocess.run(args,check=True,**kw)
def main():
    p=argparse.ArgumentParser();p.add_argument('--builder',required=True);p.add_argument('--release',required=True)
    p.add_argument('--profile',choices=['standard','advanced'],required=True);p.add_argument('--arch',choices=['amd64','arm64'],required=True)
    p.add_argument('--publish',action='store_true');a=p.parse_args()
    if not re.fullmatch(r'r[0-9]{8}-[0-9]{2}',a.release):p.error('release must be rYYYYMMDD-NN')
    policy=json.loads((HERE/'upstream.json').read_text())[a.profile]
    tag=f'linkease/dsh:{policy["dsh"]}-{a.profile}-{a.release}-{a.arch}'
    remote=f'/projects/dsh-unified/{a.release}/{a.profile}-{a.arch}'
    with tempfile.TemporaryDirectory(prefix='dsh-docker-')as tmp:
        archive=pathlib.Path(tmp)/'context.tar'
        files={f.name:f for f in HERE.iterdir()if f.suffix in ['.cjs']or f.name=='Dockerfile'}
        files.update({name:APP/'dsh/files/native'/name for name in ['gateway.cjs','package.json','package-lock.json']})
        with tarfile.open(archive,'w')as tar:
            for name,source in sorted(files.items()):tar.add(source,arcname=name)
        digest=hashlib.sha256(archive.read_bytes()).hexdigest()
        run(['ssh',a.builder,'mkdir -p '+shlex.quote(remote)])
        run(['scp',str(archive),a.builder+':'+remote+'/context.tar'])
        command=['docker','buildx','build','--builder','hermes-multiarch','--platform','linux/'+a.arch,
            '--provenance=false','--build-arg','BASE_IMAGE='+policy['base'][a.arch],
            '--build-arg','UPSTREAM_REFERENCE='+policy['base'][a.arch],'--build-arg','PROFILE='+a.profile,
            '--tag',tag,'--metadata-file','metadata.json','--push'if a.publish else'--load','.']
        script='cd '+shlex.quote(remote)+' && tar -xf context.tar && '+shlex.join(command)
        run(['ssh',a.builder,script])
        meta=subprocess.check_output(['ssh',a.builder,'cat '+shlex.quote(remote+'/metadata.json')],text=True)
        print(json.dumps({'profile':a.profile,'arch':a.arch,'tag':tag,'base':policy['base'][a.arch],
            'context_sha256':digest,'published_candidate':a.publish,'metadata':json.loads(meta)}))
if __name__=='__main__':main()
