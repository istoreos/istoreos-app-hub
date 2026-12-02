// Fixture setup only. Reads a private file, uses the official credential writer
// and never emits a credential. The caller deletes the input after provisioning.
const fs=require('node:fs'),path=require('node:path'),{createRequire}=require('node:module'),{pathToFileURL}=require('node:url');
async function main(){
  const app=process.argv[2],keyFile=process.argv[3],home='/home/node/.dsh';
  const token=fs.readFileSync(keyFile,'utf8').trim().replace(/^(['"])(.*)\1$/,'$2');
  if(process.getuid()===0){process.setgroups([]);process.setgid(1000);process.setuid(1000)}
  const req=createRequire(path.join(app,'package.json')),load=name=>import(pathToFileURL(req.resolve(name)).href);
  const {Context}=await load('@deepseek-ai/cordis');
  const {LocalCredentialProvider}=await load('@deepseek-ai/dsh-credentials-local');
  const {credentialRef}=await load('@deepseek-ai/dsh-credentials');
  const ctx=new Context(),credentials=new LocalCredentialProvider(ctx,{dshHome:home,watch:false});
  await credentials.set(credentialRef('KAIPLUS_API_KEY'),token);await ctx.fiber.dispose();
  const yaml=req('yaml'),patch=path.join(home,'profiles/web/cordis.patch.yml');
  const rows=yaml.parse(fs.readFileSync(patch,'utf8'))||[];
  const updates=[{id:'llm-pi-ai',config:{providers:{kaiplus:{displayName:'KAI Plus',baseURL:'https://token.koolcenter.com/v1',apiKeyEnv:'KAIPLUS_API_KEY',api:'openai-completions',models:[{id:'qwen3.8-flash',displayName:'Qwen 3.8 Flash',contextWindow:262144,maxTokens:32768}]}}}},
    {id:'agent-default-model',config:{provider:'kaiplus',model:'qwen3.8-flash'}}];
  for(const row of updates){const at=rows.findIndex(r=>r.id===row.id);if(at<0)rows.push(row);else rows[at]={...rows[at],...row}}
  fs.writeFileSync(patch,yaml.stringify(rows),{mode:0o600});
  console.log(JSON.stringify({test_provider_configured:true,credential_emitted:false}));
}
main().catch(()=>{console.error('Test provider setup failed');process.exitCode=1});
