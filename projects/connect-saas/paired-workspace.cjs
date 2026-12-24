'use strict';
// Reuse sessions produced by the existing DRVO one-time setup flow.
// Only an operator-controlled private worker can call this module, never an HTTP form.
const fs=require('node:fs'),path=require('node:path');
const {createRequire}=require('node:module');
const {pathToFileURL}=require('node:url');
const {attachAuthorizedBridge}=require('./authorized-bridge.cjs');
const {openSessionVault,encryptedAuthState}=require('./session-vault.cjs');
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(x);
function privateDirectory(p){const stat=fs.lstatSync(p);if(!stat.isDirectory()||(stat.mode&0o077))throw Error('private-state-required');return p}
function privateFile(p,max){const stat=fs.lstatSync(p);if(!stat.isFile()||(stat.mode&0o077)||stat.size>max)throw Error('private-state-required');return fs.readFileSync(p,'utf8').trim()}
function loadPairedState({stateRoot,tenantId,db,vault}){
 if(!uuid(tenantId)||!path.isAbsolute(stateRoot))throw Error('workspace-required');
 privateDirectory(stateRoot);
 const dir=privateDirectory(path.join(stateRoot,tenantId));
 const read=(name,max)=>{const v=vault?vault.read(name):privateFile(path.join(dir,name),max);if(typeof v!=='string'||Buffer.byteLength(v)>max)throw Error('setup-incomplete');return v.trim()};
 if(read('setup-complete',32)!=='ready')throw Error('setup-incomplete');
 const env=Object.create(null);
 for(const line of read('bridge.env',2048).split('\n')){
  const eq=line.indexOf('='),key=line.slice(0,eq),value=line.slice(eq+1);
  if(eq<1||!['WA_OWNER_NUMBER','WA_BOT_NUMBER','TG_API_ID','TG_API_HASH','STATE_DIR'].includes(key)||key in env)throw Error('invalid-config');
  env[key]=value;
 }
 const config=db.view(tenantId);
 if(env.STATE_DIR!==dir||env.WA_BOT_NUMBER!==config.bot||env.WA_OWNER_NUMBER!==config.owner||! /^[1-9][0-9]{0,9}$/.test(env.TG_API_ID||'')||Number(env.TG_API_ID)>2147483647||! /^[a-f0-9]{32}$/i.test(env.TG_API_HASH||''))throw Error('workspace-config-mismatch');
 const session=read('telegram.session',4096);
 if(!session)throw Error('setup-incomplete');
 if(vault)return {session,apiId:Number(env.TG_API_ID),apiHash:env.TG_API_HASH,dir};
 const authDir=privateDirectory(path.join(dir,'whatsapp'));
 // Refuse unsafe files rather than recursively modifying an existing session.
 for(const name of fs.readdirSync(authDir)){const s=fs.lstatSync(path.join(authDir,name));if(!s.isFile()||(s.mode&0o077))throw Error('private-state-required')}
 return {session,apiId:Number(env.TG_API_ID),apiHash:env.TG_API_HASH,authDir,dir};
}
async function existingSdk(){
 const release=path.resolve(__dirname,'../instinct-bridge');
 const req=createRequire(path.join(release,'package.json'));
 const {TelegramClient,Api}=req('teleproto'),{StringSession}=req('teleproto/sessions'),{NewMessage}=req('teleproto/events'),pino=req('pino');
 const waDir=path.join(release,'node_modules','@whiskeysockets','baileys');
 const meta=JSON.parse(fs.readFileSync(path.join(waDir,'package.json'),'utf8'));
 let entry=meta.exports?.['.']??meta.exports??meta.main;
 while(entry&&typeof entry==='object')entry=entry.import??entry.node??entry.default??entry.require;
 const file=path.resolve(waDir,typeof entry==='string'?entry:meta.main||'');
 if(!file.startsWith(waDir+path.sep))throw Error('invalid-sdk-entry');
 const {default:makeWASocket,useMultiFileAuthState,downloadMediaMessage,BufferJSON,initAuthCreds,proto}=await import(pathToFileURL(file).href);
 return {TelegramClient,Api,StringSession,NewMessage,pino,makeWASocket,useMultiFileAuthState,downloadMediaMessage,BufferJSON,initAuthCreds,proto};
}
async function openPairedWorkspace({db,registry,stateRoot,tenantId,approvedUse=false,providerAuthorized=()=>approvedUse,loadSdk=existingSdk,timeoutMs=30000,onClosed=()=>{},vaultKey}){
 if(!approvedUse||!providerAuthorized(tenantId))throw Error('provider-authorization-required');
 if(!db.pilotState(tenantId)?.consented)throw Error('owner-consent-required');
 if(!uuid(tenantId)||!path.isAbsolute(stateRoot))throw Error('workspace-required');
 privateDirectory(stateRoot);const dir=privateDirectory(path.join(stateRoot,tenantId));
 const lock=path.join(dir,'worker.lock');
 const fd=fs.openSync(lock,'wx',0o600);fs.closeSync(fd);let locked=true,vault;
 let cfg;
 try{if(vaultKey!==undefined)vault=openSessionVault({dir,tenantId,key:vaultKey});cfg=loadPairedState({db,stateRoot,tenantId,vault})}catch(e){vault?.close();fs.unlinkSync(lock);throw e}
 function unlock(){if(locked){vault?.close();fs.unlinkSync(lock);locked=false}}
 let telegram,whatsapp,bridge,save=Promise.resolve(),saveFailed=false;
 let onSave,cleaning;
 function cleanup(){if(cleaning)return cleaning;cleaning=Promise.resolve().then(async()=>{if(onSave)whatsapp?.ev.off('creds.update',onSave);await save;unlock();onClosed()});return cleaning}
 try{
  const sdk=await loadSdk();
  telegram=new sdk.TelegramClient(new sdk.StringSession(cfg.session),cfg.apiId,cfg.apiHash,{connectionRetries:3});
  telegram.setLogLevel('none');telegram.setParseMode(undefined);
  await telegram.connect();
  if(!await telegram.checkAuthorization())throw Error('telegram-not-authorized');
  const {state,saveCreds}=(vault?encryptedAuthState(vault,sdk):await sdk.useMultiFileAuthState(cfg.authDir));
  if(!state.creds.registered)throw Error('whatsapp-setup-required');
  whatsapp=sdk.makeWASocket({auth:state,logger:sdk.pino({level:'silent'}),syncFullHistory:false,shouldSyncHistoryMessage:()=>false,markOnlineOnConnect:false});
  onSave=()=>{save=save.then(saveCreds).catch(()=>{saveFailed=true;if(bridge)void bridge.close();else try{whatsapp.end(undefined)}catch{}})};
  whatsapp.ev.on('creds.update',onSave);
  await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>done(Error('whatsapp-connect-timeout')),timeoutMs);
   const listener=update=>{if(update.connection==='open')done();else if(update.connection==='close')done(Error('whatsapp-disconnected'))};
   function done(error){clearTimeout(timer);whatsapp.ev.off('connection.update',listener);error?reject(error):resolve()}
   whatsapp.ev.on('connection.update',listener);
  });
  await save;if(saveFailed)throw Error('session-save-failed');
  bridge=await attachAuthorizedBridge({db,registry,tenantId,telegram,whatsapp,newMessageEvent:new sdk.NewMessage({incoming:true}),downloadMediaMessage:sdk.downloadMediaMessage||null,Api:sdk.Api||null,logger:sdk.pino?sdk.pino({level:'silent'}):null,approvedUse:true,providerAuthorized,onClosed:()=>{void cleanup()}});
  return {async close(){try{await bridge.close()}finally{await cleanup()}}};
 }catch{
  try{if(onSave)whatsapp?.ev.off('creds.update',onSave);whatsapp?.end(undefined)}catch{}
  try{await telegram?.disconnect()}catch{}
  await save;unlock();throw Error('paired-workspace-not-ready');
 }
}
module.exports={loadPairedState,openPairedWorkspace,existingSdk};
