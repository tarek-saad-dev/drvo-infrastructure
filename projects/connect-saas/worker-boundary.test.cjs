'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto'),net=require('node:net');
const {store}=require('./app.cjs');
const {createWorkerBoundary,workerControl}=require('./worker-boundary.cjs');
test('local IPC scopes each worker, enforces unique provider binding and removes authorization on revocation',{skip:process.env.DRVO_TEST_NO_IPC==='1'},async t=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'dc-'));
 const db=store(path.join(root,'control')),uid=process.getuid(),gid=process.getgid();
 const boundaries=[];t.after(async()=>{await Promise.all(boundaries.map(x=>x.close()));db.close();fs.rmSync(root,{recursive:true,force:true})});
 const ids=await Promise.all(['alice','bob'].map(login=>db.register({invite:db.invite(),login,label:login,password:'synthetic-password-only'})));
 const bots=['201000000001','201000000003'],owners=['201000000002','201000000004'];
 const approved=new Set(ids);let now=Date.now();
 const configs=ids.map((id,i)=>{db.numbers(id,bots[i],owners[i]);db.consentPilot(id);const dir=path.join(root,String(i));fs.mkdirSync(dir,{mode:0o750});return{tenantId:id,dir,workerGid:gid,controllerUid:uid,clock:()=>now}});
 for(const c of configs)boundaries.push(await createWorkerBoundary({...c,db,providerAuthorized:id=>approved.has(id)}));
 const [a,b]=configs.map(workerControl);
 assert.deepEqual(a.view(ids[0]),{bot:bots[0],owner:owners[0],senders:[]});assert.throws(()=>a.view(ids[1]),/wrong-workspace/);
 await a.bindVerifiedAccounts(ids[0],'1234',bots[0]);
 await assert.rejects(b.bindVerifiedAccounts(ids[1],'1234',bots[1]),/binding-denied/);
 await b.bindVerifiedAccounts(ids[1],'5678',bots[1]);
 // Request with a forged tenant selector must never be honored.
 async function raw(msg){return new Promise((resolve,reject)=>{let data='';const s=net.connect(path.join(configs[0].dir,'bind.sock'));s.on('error',reject);s.on('connect',()=>s.end(JSON.stringify(msg)));s.on('data',v=>data+=v);s.on('end',()=>resolve(data))})}
 assert.equal(await raw({tenantId:ids[1],telegramId:'5678',whatsappNumber:bots[1]}),'denied');
 db.add(ids[0],'201000000005');boundaries[0].refresh();assert.deepEqual(a.view(ids[0]).senders,['201000000005']);assert.deepEqual(b.view(ids[1]).senders,[]);
 approved.delete(ids[0]);boundaries[0].refresh();assert.equal(a.authorized(ids[0]),false);assert.equal(b.authorized(ids[1]),true);
 now+=3001;assert.equal(b.authorized(ids[1]),false);boundaries[1].refresh();assert.equal(b.authorized(ids[1]),true);
 db.withdrawPilot(ids[1]);boundaries[1].refresh();assert.equal(b.authorized(ids[1]),false);
 await boundaries[1].close();assert.equal(fs.readdirSync(configs[1].dir).length,0);
});
test('refuses unsafe, occupied or unapproved worker boundary',async t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'dc-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
 const id=crypto.randomUUID(),uid=process.getuid(),gid=process.getgid();
 const cfg={tenantId:id,dir,workerGid:gid,controllerUid:uid,db:{pilotState:()=>({consented:true}),view:()=>({bot:'201000000001',owner:'201000000002',senders:[]})},providerAuthorized:()=>false};
 await assert.rejects(createWorkerBoundary(cfg),/unsafe-boundary/);
 fs.chmodSync(dir,0o750);await assert.rejects(createWorkerBoundary(cfg),/worker-not-authorized/);
 fs.writeFileSync(path.join(dir,'lease.json'),'{}');await assert.rejects(createWorkerBoundary(cfg),/boundary-not-empty/);
});

test('worker lease only exposes scoped configuration and fails closed when stale or tampered',t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'dc-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));fs.chmodSync(dir,0o750);
 const id=crypto.randomUUID(),uid=process.getuid(),gid=process.getgid();let now=Date.now();
 const w=workerControl({tenantId:id,dir,workerGid:gid,controllerUid:uid,clock:()=>now});
 const file=path.join(dir,'lease.json'),lease={tenantId:id,allowed:true,expires:now+3000,bot:'201000000001',owner:'201000000002',senders:[]};
 assert.equal(w.authorized(id),false);fs.writeFileSync(file,JSON.stringify(lease),{mode:0o640});
 assert.equal(w.authorized(id),true);assert.equal(w.authorized(crypto.randomUUID()),false);
 now+=3001;assert.equal(w.authorized(id),false);now-=3001;
 fs.chmodSync(file,0o666);assert.equal(w.authorized(id),false);
 fs.unlinkSync(file);fs.symlinkSync('/dev/null',file);assert.equal(w.authorized(id),false);
});
test('isolated runtime refuses to initialize a provider SDK without an active scoped lease',async t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'dc-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));fs.chmodSync(dir,0o750);
 let touched=false;const {startIsolatedWorker}=require('./isolated-worker.cjs');
 await assert.rejects(startIsolatedWorker({tenantId:crypto.randomUUID(),controlDir:dir,stateRoot:path.join(dir,'state'),routingDir:path.join(dir,'routing'),controllerUid:process.getuid(),workerGid:process.getgid(),loadSdk:async()=>{touched=true}}),/worker-not-authorized/);
 assert.equal(touched,false);assert.deepEqual(fs.readdirSync(dir),[]);
});
