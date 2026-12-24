'use strict';
// Trusted controller exports only the current workspace's routing configuration.
// Session files remain inside the worker's private state directory; no worker
// receives the control SQLite database, authentication secrets or other tenants.
const fs=require('node:fs'),path=require('node:path'),net=require('node:net'),crypto=require('node:crypto');
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(x);
const phone=x=>typeof x==='string'&&/^[1-9][0-9]{7,14}$/.test(x);
const MAX_LEASE=3000;
function checkDir(dir,uid,gid){
 if(!path.isAbsolute(dir)||fs.realpathSync(dir)!==dir)throw Error('unsafe-boundary');
 const s=fs.lstatSync(dir);
 if(!s.isDirectory()||s.uid!==uid||s.gid!==gid||(s.mode&0o777)!==0o750)throw Error('unsafe-boundary');
}
function readLease(dir,id,uid,gid,clock){
 checkDir(dir,uid,gid);
 const fd=fs.openSync(path.join(dir,'lease.json'),fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);
 try{
  const s=fs.fstatSync(fd);
  if(!s.isFile()||s.uid!==uid||s.gid!==gid||(s.mode&0o777)!==0o640||s.size>4096)throw Error('unsafe-lease');
  const x=JSON.parse(fs.readFileSync(fd,'utf8')),now=clock();
  if(x.tenantId!==id||x.allowed!==true||!Number.isSafeInteger(x.expires)||x.expires<=now||x.expires>now+MAX_LEASE||
     !phone(x.bot)||!phone(x.owner)||x.bot===x.owner||!Array.isArray(x.senders)||x.senders.length>19||
     x.senders.some(n=>!phone(n)||n===x.bot||n===x.owner)||new Set(x.senders).size!==x.senders.length)throw Error('worker-not-authorized');
  return x;
 }finally{fs.closeSync(fd)}
}
async function createWorkerBoundary({db,providerAuthorized,tenantId,dir,workerGid,controllerUid=process.getuid(),clock=Date.now,refreshMs=500}){
 if(!uuid(tenantId)||!Number.isSafeInteger(workerGid)||workerGid<0||!Number.isSafeInteger(refreshMs)||refreshMs<100||refreshMs>1000)throw Error('invalid-boundary');
 checkDir(dir,controllerUid,workerGid);
 if(fs.readdirSync(dir).length)throw Error('boundary-not-empty');
 let closed=false,timer;const clients=new Set(),socketPath=path.join(dir,'bind.sock'),leasePath=path.join(dir,'lease.json');
 function current(){
  if(closed||!providerAuthorized(tenantId)||!db.pilotState(tenantId)?.consented)throw Error('worker-not-authorized');
  const t=db.view(tenantId);
  if(!phone(t.bot)||!phone(t.owner)||t.bot===t.owner)throw Error('invalid-config');
  return {tenantId,allowed:true,expires:clock()+MAX_LEASE,bot:t.bot,owner:t.owner,senders:t.senders};
 }
 function revoke(){try{fs.unlinkSync(leasePath)}catch(e){if(e.code!=='ENOENT')throw e}}
 function refresh(){
  let data;try{data=current()}catch{revoke();return}
  const tmp=path.join(dir,'.lease-'+crypto.randomUUID());
  try{fs.writeFileSync(tmp,JSON.stringify(data),{flag:'wx',mode:0o640});fs.chownSync(tmp,controllerUid,workerGid);fs.chmodSync(tmp,0o640);fs.renameSync(tmp,leasePath)}finally{if(fs.existsSync(tmp))fs.unlinkSync(tmp)}
 }
 const server=net.createServer({allowHalfOpen:true},s=>{
  if(closed||clients.size>=8){s.destroy();return}
  clients.add(s);s.setTimeout(1500,()=>s.destroy());s.on('error',()=>{});s.on('close',()=>clients.delete(s));
  let raw='',bytes=0;
  s.on('data',b=>{bytes+=b.length;if(bytes>512){s.destroy();return}raw+=b.toString('utf8')});
  s.on('end',()=>{
   try{
    const x=JSON.parse(raw),t=current();
    // Tenant selection is fixed by the socket, never supplied by a worker.
    if(Object.keys(x).length!==2||typeof x.telegramId!=='string'||! /^[1-9][0-9]{0,20}$/.test(x.telegramId)||x.whatsappNumber!==t.bot)throw Error('invalid-binding');
    db.bindVerifiedAccounts(tenantId,x.telegramId,x.whatsappNumber);
    s.end('ok');
   }catch{s.end('denied')}
  });
 });
 try{
  current();
  await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(socketPath,resolve)});
  fs.chownSync(socketPath,controllerUid,workerGid);fs.chmodSync(socketPath,0o660);
  refresh();
  timer=setInterval(()=>{try{refresh()}catch{try{revoke()}catch{}}},refreshMs);timer.unref();
 }catch(e){server.close();try{revoke()}catch{};throw e}
 return {refresh,async close(){
  if(closed)return;closed=true;clearInterval(timer);revoke();for(const s of clients)s.destroy();
  await new Promise(resolve=>server.close(resolve));
 }};
}
function workerControl({tenantId,dir,workerGid,controllerUid=0,clock=Date.now}){
 if(!uuid(tenantId)||!Number.isSafeInteger(workerGid)||workerGid<0)throw Error('invalid-boundary');
 const lease=id=>{if(id!==tenantId)throw Error('wrong-workspace');return readLease(dir,id,controllerUid,workerGid,clock)};
 return {
  authorized(id){try{lease(id);return true}catch{return false}},
  view(id){const t=lease(id);return {bot:t.bot,owner:t.owner,senders:t.senders}},
  pilotState(id){try{lease(id);return {consented:true}}catch{return {consented:false}}},
  async bindVerifiedAccounts(id,tg,wa){
   const t=lease(id);if(wa!==t.bot||typeof tg!=='string'||! /^[1-9][0-9]{0,20}$/.test(tg))throw Error('invalid-binding');
   const sock=path.join(dir,'bind.sock'),st=fs.lstatSync(sock);
   if(!st.isSocket()||st.uid!==controllerUid||st.gid!==workerGid||(st.mode&0o777)!==0o660)throw Error('unsafe-binding-socket');
   await new Promise((resolve,reject)=>{
    const s=net.connect(sock),fail=()=>{s.destroy();reject(Error('binding-denied'))};let data='';
    s.setTimeout(2000,fail);s.on('error',fail);s.on('connect',()=>s.end(JSON.stringify({telegramId:tg,whatsappNumber:wa})));
    s.on('data',b=>{data+=b.toString();if(data.length>16)fail()});
    s.on('end',()=>{if(data==='ok')resolve();else fail()});s.on('close',()=>{if(data!=='ok')fail()});
   });
  }
 };
}
module.exports={createWorkerBoundary,workerControl};
