'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),{EventEmitter}=require('node:events'),crypto=require('node:crypto');
const {store,createApp}=require('./app.cjs'),{pairWorkspace,createPairingManager}=require('./pairing.cjs'),{loadPairedState}=require('./paired-workspace.cjs'),{createPilotRuntime}=require('./pilot-runtime.cjs');
async function fixture(t){
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-pairing-test-'));const db=store(path.join(root,'db'));const stateRoot=path.join(root,'state');fs.mkdirSync(stateRoot,{mode:0o700});
 t.after(()=>{db.close();fs.rmSync(root,{recursive:true,force:true})});
 const a=await db.register({invite:db.invite(),login:'alice',label:'A',password:'test-only-password-47'}),b=await db.register({invite:db.invite(),login:'bobby',label:'B',password:'test-only-password-47'});
 db.numbers(a,'201000000001','201000000002');db.numbers(b,'201000000003','201000000004');
 return {db,stateRoot,a,b};
}
function mocks(){
 const steps=[];let sockets=0;
 class TelegramClient{setLogLevel(){}async connect(){}async start({phoneNumber,phoneCode}){assert.equal(await phoneNumber(),'+201000000006');assert.equal(await phoneCode(),'mock-code')}get session(){return {save:()=> 'mock-session'}}async getMe(){return{id:'10',phone:'201000000006',bot:false}}async getEntity(){return{id:'30',bot:true}}async disconnect(){}}
 const loadSdk=async()=>({TelegramClient,StringSession:class{},pino:()=>{},useMultiFileAuthState:async authDir=>({state:{creds:{registered:false}},saveCreds:async()=>fs.writeFileSync(path.join(authDir,'creds.json'),'{}',{mode:0o600})}),makeWASocket:()=>{
  sockets++;const ev=new EventEmitter();const socket={ev,user:{id:'201000000001@s.whatsapp.net'},end(){},async requestPairingCode(n){assert.equal(n,'201000000001');setImmediate(()=>{ev.emit('creds.update');ev.emit('connection.update',{connection:'open'})});return 'mock-link'}};setImmediate(()=>ev.emit('connection.update',{qr:'mock'}));return socket
 }});
 return {loadSdk,controller:{waitFor:async stage=>{steps.push(stage);return 'mock-code'},processing(){steps.push('processing')},pair(code){steps.push(code)}},steps,get sockets(){return sockets}};
}
test('each owner pairs their own configured numbers; reproduces old state format without overwriting sessions',async t=>{
 const {db,stateRoot,a,b}=await fixture(t),m=mocks(),abort=new AbortController();
 const config={owner:'201000000002',bot:'201000000001',telegram:'201000000006',apiId:'123',apiHash:'a'.repeat(32)};
 const args={db,stateRoot,tenantId:a,config,signal:abort.signal,approvedUse:true,loadSdk:m.loadSdk,controller:m.controller};
 await assert.rejects(pairWorkspace(args),/pairing-not-authorized/);assert.equal(fs.existsSync(path.join(stateRoot,a)),false);
 db.consentPilot(a);
 await assert.rejects(pairWorkspace({...args,config:{...config,bot:'201000000003'}}),/pairing-config-invalid/);
 await pairWorkspace(args);assert.equal(m.sockets,1);assert.deepEqual(m.steps,['telegram-code','processing','mock-link']);
 assert.equal(loadPairedState({db,stateRoot,tenantId:a}).session,'mock-session');
 assert.equal(fs.existsSync(path.join(stateRoot,b)),false);await assert.rejects(pairWorkspace(args),/EEXIST/);
});
test('dashboard pairing is owner-consented, provider-gated, and scoped to the logged in tenant',async t=>{
 const {db,stateRoot,a,b}=await fixture(t);let authorized=false;
 const manager=createPairingManager({db,stateRoot,providerAuthorized:()=>authorized,portalFactory:()=>({server:{emit(_,req,res){res.writeHead(200);res.end('owner-only pairing')}}})});
 t.after(()=>manager.close());
 const app=createApp({db,origin:'http://local.test',secure:true,pairing:manager,providerAuthorized:()=>authorized});
 await new Promise(r=>app.listen(0,'127.0.0.1',r));t.after(()=>new Promise(r=>app.close(r)));
 const base='http://127.0.0.1:'+app.address().port,ca='drvo_connect='+db.session(a),cb='drvo_connect='+db.session(b);
 async function get(url,cookie){return fetch(base+url,{headers:{cookie},redirect:'manual'})}
 const html=await (await get('/',ca)).text(),csrf=html.match(/name="csrf" value="([a-f0-9]{64})"/)[1];
 async function post(route,body){return fetch(base+route,{method:'POST',redirect:'manual',headers:{cookie:ca,origin:'http://local.test','content-type':'application/x-www-form-urlencoded'},body:new URLSearchParams({csrf,...body})})}
 assert.equal((await post('/pair',{})).status,400);assert.equal((await post('/consent',{accept:'yes'})).status,303);
 assert.equal((await post('/pair',{})).status,400);authorized=true;
 const setup=await post('/pair',{});assert.equal(setup.status,303);const p=setup.headers.get('location').split('#')[0];
 assert.match(p,/^\/_pair_[a-f0-9]{32}\/$/);assert.equal((await get(p,cb)).status,403);
 assert.equal(await (await get(p,ca)).text(),'owner-only pairing');
 await post('/withdraw',{});assert.equal((await get(p,ca)).status,403);assert.equal(db.pilotState(b).consented,false);
});
test('runtime cannot start without permission or owner consent, max capacity and stop are scoped',async t=>{
 const {db,a,b}=await fixture(t);let authorized=false,closes=0;
 const runtime=createPilotRuntime({db,providerAuthorized:()=>authorized,open:async()=>({close:async()=>{closes++}}),maxActive:1});
 await assert.rejects(runtime.start(a),/pilot-not-authorized/);authorized=true;await assert.rejects(runtime.start(a),/pilot-not-authorized/);
 db.consentPilot(a);db.consentPilot(b);await runtime.start(a);assert.equal(runtime.status(a),'connected');assert.equal(runtime.status(b),'stopped');
 await assert.rejects(runtime.start(b),/pilot-busy/);await runtime.stop(b);assert.equal(closes,0);
 db.withdrawPilot(a);await runtime.stop(a);assert.equal(closes,1);assert.equal(runtime.status(a),'stopped');await runtime.close();
});
test('reuses legacy single-use portal and requires both authenticated workspace and setup cookie',async t=>{
 const {db,stateRoot,a,b}=await fixture(t);
 const portalPath=path.join(__dirname,'../instinct-bridge/setup/portal.cjs');
 const legacy=require(fs.existsSync(portalPath)?portalPath:path.join(__dirname,'../setup-portal/portal.cjs'));
 db.consentPilot(a);
 let paired=0;
 const manager=createPairingManager({db,stateRoot,providerAuthorized:()=>true,portalFactory:legacy.createPortal,performPair:async()=>{paired++}});
 t.after(()=>manager.close());
 const app=createApp({db,origin:'http://local.test',secure:true,pairing:manager,providerAuthorized:()=>true});
 await new Promise(r=>app.listen(0,'127.0.0.1',r));t.after(()=>new Promise(r=>app.close(r)));
 const base='http://127.0.0.1:'+app.address().port,ca='drvo_connect='+db.session(a),cb='drvo_connect='+db.session(b);
 const url=manager.issue(a),[p,secret]=url.split('#');
 async function get(url,cookie){return fetch(base+url,{headers:{cookie},redirect:'manual'})}
 async function post(url,form,cookie){return fetch(base+url,{method:'POST',redirect:'manual',headers:{cookie,origin:'http://local.test','content-type':'application/x-www-form-urlencoded'},body:new URLSearchParams(form)})}
 assert.match(await (await get(p,ca)).text(),/رابط خاص صالح لمرة واحدة/);
 assert.equal((await post(p+'login',{token:secret},cb)).status,403);
 const login=await post(p+'login',{token:secret},ca);assert.equal(login.status,303);
 const cookie=ca+'; '+login.headers.get('set-cookie').split(';')[0];
 const config=await (await get(p,cookie)).text();assert.match(config,/Telegram API ID/);
 const csrf=config.match(/name="csrf" value="([a-f0-9]{64})"/)[1];
 assert.equal((await post(p+'config',{csrf,owner:'201000000002',bot:'201000000001',telegram:'201000000006',apiId:'123',apiHash:'a'.repeat(32)},cookie)).status,303);
 await new Promise(r=>setImmediate(r));assert.equal(paired,1);assert.match(await (await get(p,cookie)).text(),/تم تسجيل الدخول للحسابين/);
 assert.equal((await post(p+'login',{token:secret},ca)).status,403);
 manager.cancel(a);assert.equal((await get(p,cookie)).status,403);
});
