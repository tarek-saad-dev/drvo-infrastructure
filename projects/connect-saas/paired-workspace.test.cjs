'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto'),{EventEmitter}=require('node:events');
const {loadPairedState,openPairedWorkspace}=require('./paired-workspace.cjs');
function fixture(t){
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-pair-test-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
 const id=crypto.randomUUID(),dir=path.join(root,id);fs.mkdirSync(dir,{mode:0o700});fs.mkdirSync(path.join(dir,'whatsapp'),{mode:0o700});
 const put=(name,text)=>fs.writeFileSync(path.join(dir,name),text,{mode:0o600});
 put('setup-complete','ready');put('telegram.session','mock-only');put('bridge.env',['WA_OWNER_NUMBER=201000000002','WA_BOT_NUMBER=201000000001','TG_API_ID=123','TG_API_HASH='+ 'a'.repeat(32),'STATE_DIR='+dir].join('\n'));put('whatsapp/creds.json','{}');
 const config={bot:'201000000001',owner:'201000000002',senders:[]};
 const db={view:()=>config,bindVerifiedAccounts(){},pilotState:()=>({consented:true})};
 return {root,id,dir,db,config};
}
test('existing paired files are scoped to workspace and refuse unsafe modes and mismatched accounts',t=>{
 const {root,id,dir,db,config}=fixture(t);const args={stateRoot:root,tenantId:id,db};
 assert.equal(loadPairedState(args).authDir,path.join(dir,'whatsapp'));
 config.bot='201000000003';assert.throws(()=>loadPairedState(args),/workspace-config-mismatch/);config.bot='201000000001';
 fs.chmodSync(path.join(dir,'telegram.session'),0o644);assert.throws(()=>loadPairedState(args),/private-state-required/);
 assert.throws(()=>loadPairedState({...args,tenantId:'../bad'}),/workspace-required/);
});
test('worker can reuse existing sessions through supplied SDK; prevents concurrent opens; closes and cleans lock',async t=>{
 const {root,id,dir,db}=fixture(t),handlers=new Set(),ev=new EventEmitter();
 let closed=false,disconnected=false,registered=0;
 const socket={ev,user:{id:'201000000001@s.whatsapp.net'},sendMessage:async()=>{},end(){closed=true}};
 class TelegramClient {setLogLevel(){}setParseMode(){}async connect(){}async checkAuthorization(){return true}async getMe(){return{id:'10'}}async getEntity(){return{id:'30',bot:true}}addEventHandler(h){handlers.add(h)}removeEventHandler(h){handlers.delete(h)}async disconnect(){disconnected=true}}
 const loadSdk=async()=>({TelegramClient,StringSession:class{},NewMessage:class{},pino:()=>{},useMultiFileAuthState:async()=>({state:{creds:{registered:true}},saveCreds:async()=>{}}),makeWASocket:()=>{setImmediate(()=>ev.emit('connection.update',{connection:'open'}));return socket}});
 const registry={register(){registered++;return {fromWhatsApp:async()=>{},fromTelegram:async()=>{},close:async()=>{}}}};
 const args={db,registry,stateRoot:root,tenantId:id,loadSdk,timeoutMs:1000};
 await assert.rejects(openPairedWorkspace(args),/provider-authorization-required/);
 const worker=await openPairedWorkspace({...args,approvedUse:true});assert.equal(registered,1);assert.equal(handlers.size,1);
 await assert.rejects(openPairedWorkspace({...args,approvedUse:true}),/EEXIST/);
 await worker.close();assert.equal(closed,true);assert.equal(disconnected,true);assert.equal(handlers.size,0);assert.equal(fs.existsSync(path.join(dir,'worker.lock')),false);
});
