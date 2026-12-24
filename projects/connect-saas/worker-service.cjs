'use strict';
// Entry point for the dedicated systemd worker identity. No CLI password, token
// or key arguments; systemd supplies an encrypted-at-rest credential as a file.
const fs=require('node:fs'),path=require('node:path');
const {startIsolatedWorker}=require('./isolated-worker.cjs');
function readSystemdKey(dir){
 if(typeof dir!=='string'||!path.isAbsolute(dir))throw Error('missing-worker-credential');
 const fd=fs.openSync(path.join(dir,'vault-key'),fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);
 try{
  const s=fs.fstatSync(fd);
  if(!s.isFile()||(s.mode&0o077)||s.size!==32||![0,process.getuid()].includes(s.uid))throw Error('invalid-worker-credential');
  return fs.readFileSync(fd);
 }finally{fs.closeSync(fd)}
}
function serviceConfig(env){
 const slot=env.CONNECT_WORKER_SLOT,tenantId=env.CONNECT_TENANT_ID;
 if(!/^[a-f0-9]{12}$/.test(slot||'')||! /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(tenantId||''))throw Error('invalid-worker-config');
 const root='/var/lib/drvo-connect-worker-'+slot;
 return {tenantId,controlDir:'/run/drvo-connect-control/'+slot,stateRoot:root+'/sessions',routingDir:root+'/routing'};
}
async function main(){
 if(process.getuid()===0)throw Error('restricted-worker-required');
 const config=serviceConfig(process.env),key=readSystemdKey(process.env.CREDENTIALS_DIRECTORY);
 let worker,stopping=false,closed=false;
 const stop=async()=>{if(stopping)return;stopping=true;try{await worker?.close()}catch{process.exitCode=1}finally{key.fill(0);process.exit(process.exitCode||0)}};
 process.once('SIGTERM',stop);process.once('SIGINT',stop);
 try{
  worker=await startIsolatedWorker({...config,workerGid:process.getgid(),vaultKey:key,onClosed:()=>{closed=true;if(worker&&!stopping)void stop()}});
  if(closed)await stop();
  else process.stdout.write('CONNECT_WORKER_CONNECTED\n');
 }finally{key.fill(0)}
}
if(require.main===module)main().catch(()=>{process.stderr.write('CONNECT_WORKER_START_DENIED\n');process.exitCode=1});
module.exports={readSystemdKey,serviceConfig};
