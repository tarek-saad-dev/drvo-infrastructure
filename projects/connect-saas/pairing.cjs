'use strict';
// Private owner-operated pairing, compatible with the old setup portal's session format.
// The provider authorization gate is operator-controlled, not a user checkbox.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {pn,phoneJid}=require('../instinct-bridge/relay.cjs');
const {existingSdk}=require('./paired-workspace.cjs');
const {openSessionVault,encryptedAuthState}=require('./session-vault.cjs');
const idOk=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(x);
const phone=x=>typeof x==='string'&&/^[1-9][0-9]{7,14}$/.test(x);
const privateDir=p=>{const s=fs.lstatSync(p);if(!s.isDirectory()||(s.mode&0o077))throw Error('private-state-required')};
const waitAbort=(signal,promise)=>new Promise((resolve,reject)=>{
 if(signal.aborted)return reject(Error('pairing-expired'));
 const abort=()=>reject(Error('pairing-expired'));signal.addEventListener('abort',abort,{once:true});
 Promise.resolve(promise).then(resolve,reject).finally(()=>signal.removeEventListener('abort',abort));
});
async function pairWorkspace({db,tenantId,stateRoot,approvedUse=false,providerAuthorized=()=>approvedUse,config:f,controller:c,signal,loadSdk=existingSdk,vaultKey}){
 if(!approvedUse||!providerAuthorized(tenantId)||!db.pilotState(tenantId)?.consented)throw Error('pairing-not-authorized');
 if(!idOk(tenantId)||!path.isAbsolute(stateRoot)||!signal)throw Error('workspace-required');
 const current=db.view(tenantId);
 if(!phone(f?.owner)||!phone(f.bot)||!phone(f.telegram)||f.owner!==current.owner||f.bot!==current.bot||f.owner===f.bot||! /^[1-9][0-9]{0,9}$/.test(f.apiId||'')||Number(f.apiId)>2147483647||! /^[a-f0-9]{32}$/i.test(f.apiHash||''))throw Error('pairing-config-invalid');
 privateDir(stateRoot);const dir=path.join(stateRoot,tenantId);
 // Clean up an abandoned/expired incomplete pairing directory if no verified binding or completed setup exists.
 if(signal.aborted)throw Error('pairing-expired');
 if(fs.existsSync(dir)&&!fs.existsSync(path.join(dir,'worker.lock'))&&!fs.existsSync(path.join(dir,'setup-complete'))&&!db.binding?.(tenantId)){
  const st=fs.lstatSync(dir);
  if(st.isDirectory()&&!(st.mode&0o077))fs.rmSync(dir,{recursive:true,force:true});
 }
 fs.mkdirSync(dir,{mode:0o700});
 let telegram,whatsapp,saving=Promise.resolve(),saveFailed=false,vault;
 const check=()=>{if(signal.aborted||!providerAuthorized(tenantId)||!db.pilotState(tenantId)?.consented)throw Error('pairing-expired');const t=db.view(tenantId);if(t.owner!==f.owner||t.bot!==f.bot)throw Error('pairing-config-changed')};
 const write=(name,data)=>{check();if(vault){if(vault.read(name)!==null)throw Error('session-exists');vault.write(name,data)}else fs.writeFileSync(path.join(dir,name),data,{flag:'wx',mode:0o600})};
 try{
  if(vaultKey!==undefined)vault=openSessionVault({dir,tenantId,key:vaultKey,create:true});
  const sdk=await waitAbort(signal,loadSdk());
  telegram=new sdk.TelegramClient(new sdk.StringSession(''),Number(f.apiId),f.apiHash,{connectionRetries:3});telegram.setLogLevel('none');
  await waitAbort(signal,telegram.connect());
  await waitAbort(signal,telegram.start({phoneNumber:async()=> '+'+f.telegram,phoneCode:()=>waitAbort(signal,c.waitFor('telegram-code')),password:()=>waitAbort(signal,c.waitFor('telegram-password')),onError:e=>{throw e}}));
  check();const me=await waitAbort(signal,telegram.getMe()),peer=await waitAbort(signal,telegram.getEntity('instinct_telegram_bot'));
  if(me?.bot||String(me?.phone||'').replace(/^\+/,'')!==f.telegram||!peer?.bot||!peer.id||!me.id)throw Error('telegram-account-invalid');
  // Preserve an incomplete session for explicit owner revocation if later pairing fails.
  write('telegram.session',telegram.session.save());await telegram.disconnect();telegram=null;
  const authDir=path.join(dir,'whatsapp');if(!vault)fs.mkdirSync(authDir,{mode:0o700});c.processing();
  async function connectWa(restarts=0){
   check();const {state,saveCreds}=(vault?encryptedAuthState(vault,sdk,{create:true}):await waitAbort(signal,sdk.useMultiFileAuthState(authDir)));
   if(signal.aborted)throw Error('pairing-expired');
   const s=sdk.makeWASocket({auth:state,logger:sdk.pino({level:'silent'}),syncFullHistory:false,shouldSyncHistoryMessage:()=>false,markOnlineOnConnect:false});whatsapp=s;
   const outcome=await new Promise((resolve,reject)=>{
    let finished=false,requested=false;
    const onSave=()=>{saving=saving.then(saveCreds).catch(()=>{saveFailed=true;done(Error('session-save-failed'))})};
    const onAbort=()=>done(Error('pairing-expired'));
    function done(error,result){if(finished)return;finished=true;signal.removeEventListener('abort',onAbort);s.ev.off('connection.update',onUpdate);s.ev.off('creds.update',onSave);error?reject(error):resolve(result)}
    async function onUpdate(event){if(finished)return;try{
      check();
      if(event.qr&&!state.creds.registered&&!requested){requested=true;const code=await waitAbort(signal,s.requestPairingCode(f.bot));if(!finished){check();c.pair(code)}}
      if(event.connection==='open'){const actual=pn(s.user?.id)||pn(s.user?.phoneNumber);if(actual!==phoneJid(f.bot))return done(Error('whatsapp-account-invalid'));await saving;if(saveFailed)return done(Error('session-save-failed'));done(null,'open')}
      if(event.connection==='close'){await saving;done(null,event.lastDisconnect?.error?.output?.statusCode===515?'restart':'closed')}
    }catch{done(Error('pairing-failed'))}}
    s.ev.on('creds.update',onSave);s.ev.on('connection.update',onUpdate);signal.addEventListener('abort',onAbort,{once:true});if(signal.aborted)onAbort();
   });
   try{s.end(undefined)}catch{}whatsapp=null;
   if(outcome==='restart'&&restarts<2)return connectWa(restarts+1);
   if(outcome!=='open')throw Error('whatsapp-pairing-failed');
  }
  await connectWa();
  check();await db.bindVerifiedAccounts(tenantId,String(me.id),f.bot);
  write('bridge.env',['WA_OWNER_NUMBER='+f.owner,'WA_BOT_NUMBER='+f.bot,'TG_API_ID='+f.apiId,'TG_API_HASH='+f.apiHash,'STATE_DIR='+dir].join('\n')+'\n');
  write('setup-complete','ready\n');
  return true;
 }finally{
  try{whatsapp?.end(undefined)}catch{}try{await telegram?.disconnect()}catch{}await saving;vault?.close();
 }
}
function createPairingManager({db,stateRoot,providerAuthorized=()=>false,portalFactory,performPair=pairWorkspace,getVaultKey=null,basePath='',ttl=25*60*1000,maxConcurrent=3}){
 const entries=new Map(),paths=new Map();
 function cancel(tenantId){const e=entries.get(tenantId);if(!e)return;entries.delete(tenantId);paths.delete(e.path);clearTimeout(e.timer);e.abort.abort()}
 return {
  issue(tenantId){
   if(!providerAuthorized(tenantId)||!db.pilotState(tenantId)?.consented)throw Error('pairing-not-authorized');
   if(entries.get(tenantId)?.finished)cancel(tenantId);
   if(entries.has(tenantId)||entries.size>=maxConcurrent)throw Error('pairing-busy');
   const secret=crypto.randomBytes(32).toString('hex'),p='/_pair_'+crypto.randomBytes(16).toString('hex')+'/',abort=new AbortController();
   const create=portalFactory||require('../instinct-bridge/setup/portal.cjs').createPortal;
   const entry={path:p,abort,tenantId,finished:false};
   const portal=create({tokenHash:crypto.createHash('sha256').update(secret).digest('hex'),basePath:p,ttl,begin:async(f,c)=>{
    let vaultKey;
    try{
     if(getVaultKey)vaultKey=getVaultKey(tenantId);
     await performPair({db,tenantId,stateRoot,approvedUse:providerAuthorized(tenantId),providerAuthorized,config:f,controller:c,signal:abort.signal,...(vaultKey!==undefined?{vaultKey}:{})});
     if(!abort.signal.aborted)c.complete();
    }catch(err){
     if(!abort.signal.aborted){
      const map={'pairing-expired':'PAIRING_EXPIRED','pairing-config-invalid':'PAIRING_CONFIG_INVALID','telegram-account-invalid':'TELEGRAM_ACCOUNT_INVALID','whatsapp-account-invalid':'WHATSAPP_ACCOUNT_INVALID','whatsapp-pairing-failed':'WHATSAPP_PAIRING_FAILED','PHONE_CODE_INVALID':'PHONE_CODE_INVALID','PHONE_CODE_EXPIRED':'PHONE_CODE_EXPIRED','PASSWORD_HASH_INVALID':'PASSWORD_HASH_INVALID'};
      c.fail(map[err?.message]||map[err?.errorMessage]||'PAIRING_REVIEW_REQUIRED');
     }
    }
    finally{vaultKey?.fill(0);entry.finished=true}
   }});
   entry.portal=portal;entry.timer=setTimeout(()=>cancel(tenantId),ttl);entry.timer.unref();entries.set(tenantId,entry);paths.set(p,entry);
   return p+'#'+secret;
  },
  handle(req,res,tenantId){
   const rawUrl=req.url.split('?',1)[0];
   const scoped=basePath&&rawUrl.startsWith(basePath+'/')?rawUrl.slice(basePath.length):rawUrl;
   const p=scoped.match(/^\/_pair_[a-f0-9]{32}\//)?.[0];if(!p)return false;
   const e=paths.get(p);
   if(!e||e.tenantId!==tenantId||!providerAuthorized(tenantId)||!db.pilotState(tenantId)?.consented){res.writeHead(403,{'Cache-Control':'no-store'});res.end('غير مصرح');return true}
   req.url='/'+scoped.slice(p.length);
   if(basePath){
    const origHead=res.writeHead.bind(res),origEnd=res.end.bind(res);
    res.writeHead=(code,headers)=>{
     if(headers&&typeof headers==='object'){
      const next={...headers};
      if(typeof next.Location==='string'&&next.Location.startsWith(p))next.Location=basePath+next.Location;
      if(typeof next['Set-Cookie']==='string')next['Set-Cookie']=next['Set-Cookie'].replace('Path='+p,'Path='+basePath+p);
      if(next['Referrer-Policy']==='no-referrer')next['Referrer-Policy']='same-origin';
      return origHead(code,next);
     }
     return origHead(code,headers);
    };
    res.end=(chunk,enc,cb)=>{
     if(typeof chunk==='string')chunk=chunk.replaceAll('action="'+p,'action="'+basePath+p).replaceAll('href="'+p,'href="'+basePath+p);
     return origEnd(chunk,enc,cb);
    };
   }
   e.portal.server.emit('request',req,res);return true;
  },
  cancel,close(){for(const id of [...entries.keys()])cancel(id)}
 };
}
module.exports={pairWorkspace,createPairingManager};
