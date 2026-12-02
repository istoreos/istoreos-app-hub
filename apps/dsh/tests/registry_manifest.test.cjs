const {test}=require('node:test'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {manifestOf}=require('../dsh/files/native/registry.cjs');
const hash=b=>'sha256:'+crypto.createHash('sha256').update(b).digest('hex');
test('OCI transport rejects modified identity, budgets and encodings',()=>{
  const config='sha256:'+'a'.repeat(64),layer={digest:'sha256:'+'b'.repeat(64),size:128,mediaType:'application/vnd.oci.image.layer.v1.tar+gzip'};
  const manifest={schemaVersion:2,config:{digest:config,size:64},layers:[layer]};
  const bytes=Buffer.from(JSON.stringify(manifest)),artifact={reference:'linkease/dsh-native-deps@'+hash(bytes),config_id:config,wire_bytes:256};
  assert.equal(manifestOf(bytes,artifact).layers.length,1);
  assert.throws(()=>manifestOf(Buffer.concat([bytes,Buffer.from(' ')]),artifact),/digest/);
  assert.throws(()=>manifestOf(bytes,{...artifact,config_id:'sha256:'+'c'.repeat(64)}),/manifest/);
  assert.throws(()=>manifestOf(bytes,{...artifact,wire_bytes:100}),/descriptor|budget/);
  const changed=Buffer.from(JSON.stringify({...manifest,layers:[{...layer,mediaType:'application/tar'}]}));
  assert.throws(()=>manifestOf(changed,{...artifact,reference:'linkease/dsh-native-deps@'+hash(changed)}),/encoding/);
});
