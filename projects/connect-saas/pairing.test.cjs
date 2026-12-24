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
function mocks({telegramPhone='201000000006',telegramId='10',waBot='201000000001',session='mock-session'}={}){
 const steps=[];let sockets=0;
 class TelegramClient{setLogLevel(){}async connect(){}async start({phoneNumber,phoneCode}){assert.equal(await phoneNumber(),'+'+telegramPhone);assert.equal(await phoneCode(),'mock-code')}get session(){return {save:()=>session}}async getMe(){return{id:telegramId,phone:telegramPhone,bot:false}}async getEntity(){return{id:'30',bot:true}}async disconnect(){}}
 const loadSdk=async()=>({TelegramClient,StringSession:class{},pino:()=>{},useMultiFileAuthState:async authDir=>({state:{creds:{registered:false}},saveCreds:async()=>fs.writeFileSync(path.join(authDir,'creds.json'),'{}',{mode:0o600})}),makeWASocket:()=>{
  sockets++;const ev=new EventEmitter();const socket={ev,user:{id:waBot+'@s.whatsapp.net'},end(){},async requestPairingCode(n){assert.equal(n,waBot);setImmediate(()=>{ev.emit('creds.update');ev.emit('connection.update',{connection:'open'})});return 'mock-link'}};setImmediate(()=>ev.emit('connection.update',{qr:'mock'}));return socket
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
test('runtime rechecks provider authorization and stops only the revoked workspace',async t=>{
 const {db,a,b}=await fixture(t);const approvals=new Set([a,b]),closed=[];
 db.consentPilot(a);db.consentPilot(b);
 const runtime=createPilotRuntime({db,providerAuthorized:id=>approvals.has(id),open:async id=>({close:async()=>{closed.push(id)}})});
 t.after(()=>runtime.close());
 await runtime.start(a);await runtime.start(b);approvals.delete(a);runtime.recheck();
 await new Promise(r=>setImmediate(r));assert.equal(runtime.status(a),'stopped');assert.equal(runtime.status(b),'connected');assert.deepEqual(closed,[a]);
});

test('same pairing and session-reuse flow supports two independently verified accounts and routes their replies separately',async t=>{
 const {db,stateRoot,a,b}=await fixture(t);
 const {openPairedWorkspace}=require('./paired-workspace.cjs'),{createRegistry}=require('./relay.cjs');
 const accounts=[
  {id:a,bot:'201000000001',owner:'201000000002',telegram:'201000000006',tgId:'10'},
  {id:b,bot:'201000000003',owner:'201000000004',telegram:'201000000007',tgId:'20'}
 ];
 const approvals=new Set([a,b]);const approved=id=>approvals.has(id);
 const registry=createRegistry({db,dir:path.join(stateRoot,'routing'),requireConsent:true});
 const sessions=new Map();
 for(const account of accounts){
  const {id,bot,owner,telegram,tgId}=account;db.consentPilot(id);
  const m=mocks({telegramPhone:telegram,telegramId:tgId,waBot:bot,session:'session-'+tgId});
  await pairWorkspace({db,tenantId:id,stateRoot,approvedUse:true,providerAuthorized:approved,config:{bot,owner,telegram,apiId:'123',apiHash:'a'.repeat(32)},controller:m.controller,signal:new AbortController().signal,loadSdk:m.loadSdk});
  const handlers=new Set(),sentTG=[],sentWA=[],ev=new EventEmitter();
  const socket={ev,user:{id:bot+'@s.whatsapp.net'},sendMessage:async(target,msg)=>sentWA.push({target,msg}),end(){}};
  class StringSession{constructor(value){assert.equal(value,'session-'+tgId)}}
  class TelegramClient{setLogLevel(){}setParseMode(){}async connect(){}async checkAuthorization(){return true}async getMe(){return{id:tgId}}async getEntity(){return{id:'30',bot:true}}addEventHandler(h){handlers.add(h)}removeEventHandler(h){handlers.delete(h)}async sendMessage(_peer,payload){sentTG.push(payload.message);return{id:99}}async disconnect(){}}
  const sdk=async()=>({TelegramClient,StringSession,NewMessage:class{},pino:()=>{},useMultiFileAuthState:async dir=>{assert.equal(dir,path.join(stateRoot,id,'whatsapp'));return {state:{creds:{registered:true}},saveCreds:async()=>{}}},makeWASocket:()=>{setImmediate(()=>ev.emit('connection.update',{connection:'open'}));return socket}});
  sessions.set(id,{sdk,handlers,sentTG,sentWA,ev});
 }
 const runtime=createPilotRuntime({db,providerAuthorized:approved,open:(id,onClosed)=>openPairedWorkspace({db,registry,stateRoot,tenantId:id,approvedUse:true,providerAuthorized:approved,loadSdk:sessions.get(id).sdk,onClosed})});
 t.after(()=>runtime.close());
 await runtime.start(a);await runtime.start(b);
 const date=Math.floor(Date.now()/1000)+1;
 for(const acc of accounts){
  const s=sessions.get(acc.id);s.ev.emit('messages.upsert',{type:'notify',messages:[{key:{id:'same-message-id',remoteJid:acc.owner+'@s.whatsapp.net',fromMe:false},messageTimestamp:date,message:{conversation:'request-'+acc.tgId}}]});
 }
 await new Promise(r=>setImmediate(r));
 for(const acc of accounts){const s=sessions.get(acc.id);assert.equal(s.sentTG.length,1);assert.match(s.sentTG[0],new RegExp('request-'+acc.tgId));for(const h of s.handlers)h({isPrivate:true,message:{id:101,date,senderId:'30',chatId:'30',replyTo:{replyToMsgId:99},message:'reply-'+acc.tgId}})}
 await new Promise(r=>setImmediate(r));
 for(const acc of accounts)assert.deepEqual(sessions.get(acc.id).sentWA,[{target:acc.owner+'@s.whatsapp.net',msg:{text:'reply-'+acc.tgId}}]);
 approvals.delete(a);runtime.recheck();await new Promise(r=>setImmediate(r));assert.equal(runtime.status(a),'stopped');assert.equal(runtime.status(b),'connected');
 await runtime.close();
});

test('encrypted pairing and restart use the same provider session without plaintext or fallback',async t=>{
 const {db,stateRoot,a}=await fixture(t),m=mocks(),key=crypto.randomBytes(32),dir=path.join(stateRoot,a);
 const {openSessionVault}=require('./session-vault.cjs'),{openPairedWorkspace}=require('./paired-workspace.cjs'),{createRegistry}=require('./relay.cjs');
 const codec={BufferJSON:{replacer:(_k,v)=>v,reviver:(_k,v)=>v},initAuthCreds:()=>({registered:false}),proto:{Message:{AppStateSyncKeyData:{fromObject:x=>x}}}};
 db.consentPilot(a);
 const loadSdk=async()=>{const sdk=await m.loadSdk();return {...sdk,...codec,useMultiFileAuthState:()=>{throw Error('plaintext fallback')},makeWASocket:opts=>{const s=sdk.makeWASocket(opts),pair=s.requestPairingCode;s.requestPairingCode=async n=>{opts.auth.creds.registered=true;return pair(n)};return s}}};
 await pairWorkspace({db,stateRoot,tenantId:a,approvedUse:true,config:{owner:'201000000002',bot:'201000000001',telegram:'201000000006',apiId:'123',apiHash:'a'.repeat(32)},signal:new AbortController().signal,loadSdk,controller:m.controller,vaultKey:key});
 assert.deepEqual(fs.readdirSync(dir),['session.sqlite']);
 const v=openSessionVault({dir,tenantId:a,key});assert.equal(loadPairedState({db,stateRoot,tenantId:a,vault:v}).session,'mock-session');v.close();
 assert.equal(fs.readFileSync(path.join(dir,'session.sqlite')).includes('mock-session'),false);
 const ev=new EventEmitter();const socket={ev,user:{id:'201000000001@s.whatsapp.net'},end(){},sendMessage:async()=>{}};
 class StringSession{constructor(s){assert.equal(s,'mock-session')}}
 class TelegramClient{setLogLevel(){}setParseMode(){}async connect(){}async checkAuthorization(){return true}async getMe(){return{id:'10'}}async getEntity(){return{id:'30',bot:true}}addEventHandler(){}removeEventHandler(){}async disconnect(){}}
 const registry=createRegistry({db,dir:path.join(stateRoot,'routing')});
 const opts={db,registry,stateRoot,tenantId:a,approvedUse:true,loadSdk:async()=>({...codec,TelegramClient,StringSession,NewMessage:class{},pino:()=>{},useMultiFileAuthState:()=>{throw Error('plaintext fallback')},makeWASocket:({auth})=>{assert.equal(auth.creds.registered,true);setImmediate(()=>ev.emit('connection.update',{connection:'open'}));return socket}})};
 await assert.rejects(openPairedWorkspace({...opts,vaultKey:crypto.randomBytes(32)}),/vault-authentication-failed/);
 const worker=await openPairedWorkspace({...opts,vaultKey:key});await worker.close();assert.deepEqual(fs.readdirSync(dir),['session.sqlite']);
});
