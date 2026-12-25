'use strict';
// Internal runtime boundary for verified, authorized provider adapters.
// Never expose register() to dashboard requests or accept identity from a form.
const fs=require('node:fs'),path=require('node:path'),{createHash}=require('node:crypto');
const {phoneJid,createRelay,tgText}=require('../instinct-bridge/relay.cjs');
const {incoming,createRouting,requestCaption}=require('../instinct-bridge/number-routing.cjs');
const numeric=x=>typeof x==='string'&&/^[1-9][0-9]{0,20}$/.test(x);
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(x);
function createRegistry({db,dir,maxTenants=5,requireConsent=false,fallbackToSinglePending=false}){
 if(!path.isAbsolute(dir))throw Error('private-dir-required');
 fs.mkdirSync(dir,{recursive:true,mode:0o700});
 if(!fs.lstatSync(dir).isDirectory()||(fs.statSync(dir).mode&0o077))throw Error('private-dir-required');
 const live=new Map(), accounts=new Set();
 return {register({tenantId,telegramAccountId,telegramPeerId,whatsappNumber,sendTelegram,sendWhatsApp,sendTelegramVoice=null,sendTelegramMedia=null,sendWhatsAppMedia=null}){
  if(!uuid(tenantId)||!numeric(telegramAccountId)||!numeric(telegramPeerId)||typeof sendTelegram!=='function'||typeof sendWhatsApp!=='function')throw Error('invalid-adapter');
  const t=db.view(tenantId),bot=phoneJid(whatsappNumber);
  if(t.bot!==whatsappNumber||!t.owner||live.has(tenantId)||live.size>=maxTenants)throw Error('tenant-not-ready');
  const tg='tg:'+telegramAccountId,wa='wa:'+whatsappNumber;
  if(accounts.has(tg)||accounts.has(wa))throw Error('account-already-connected');
  const identity=createHash('sha256').update(JSON.stringify([tenantId,telegramAccountId,telegramPeerId,whatsappNumber])).digest('hex');
  const tenantDir=path.join(dir,tenantId+'-'+identity);
  fs.mkdirSync(tenantDir,{mode:0o700,recursive:true});
  if(!fs.lstatSync(tenantDir).isDirectory()||(fs.statSync(tenantDir).mode&0o077))throw Error('private-dir-required');
  let active=true,closing;const inFlight=new Set();
  function track(p){inFlight.add(p);void p.then(()=>inFlight.delete(p),()=>inFlight.delete(p));return p}
  const allowed={has(sender){if(!active||typeof sender!=='string'||(requireConsent&&!db.pilotState(tenantId)?.consented))return false;try{const current=db.view(tenantId);return current.bot===whatsappNumber&&[current.owner,...current.senders].includes(sender?.split('@')[0])&&sender===phoneJid(sender.split('@')[0])}catch{return false}}};
  const routing=createRouting({allowlist:allowed,dir:tenantDir});
  const start=Math.floor(Date.now()/1000);
  const shortId=tenantId.slice(0,8);
  const recentTags=new Map();
  let lastRequest=null;
  const tagRe=/\[DRVO:[0-9a-f]{32}\]/g;
  function resolveRoute(replyId,rawText){
   const text=String(rawText||'');
   const exact=routing.resolve(replyId,text);
   if(exact)return exact;
   // Handle tags wrapped in markdown (e.g. **[DRVO:...]**) or placed later in the reply.
   const tags=[...new Set(text.match(tagRe)||[])];
   if(tags.length===1&&recentTags.has(tags[0])){
    const sender=recentTags.get(tags[0]);
    if(allowed.has(sender))return {sender,tag:tags[0],text:text.replaceAll(tags[0],'').trim()};
   }
   if(tags.length>0)return null;
   if(!fallbackToSinglePending)return null;
   try{
    const current=db.view(tenantId);
    const allSenders=[current.owner,...current.senders].filter(Boolean);
    if(allSenders.length===1){
     const onlySender=phoneJid(allSenders[0]);
     if(allowed.has(onlySender))return {sender:onlySender,tag:lastRequest?.tag||null,text:text.trim()};
    }
    if(lastRequest&&Date.now()-lastRequest.at<10*60*1000&&allowed.has(lastRequest.sender)){
     return {sender:lastRequest.sender,tag:lastRequest.tag,text:text.trim()};
    }
   }catch{}
   return null;
  }
  const relay=createRelay({
    async sendTelegram(text,m){
     if(!allowed.has(m.sender))throw Error('sender-removed');
     const tag=routing.begin(m.sender);
     recentTags.set(tag,m.sender);
     if(recentTags.size>256)recentTags.delete(recentTags.keys().next().value);
     lastRequest={sender:m.sender,tag,at:Date.now()};
     let sent;
     if(m.kind==='voice'){
      if(!sendTelegramVoice)return;
      try{sent=await sendTelegramVoice(m.media,requestCaption(tag),m.sender,allowed)}
      catch(e){if(allowed.has(m.sender)){const note=e?.message==='voice-too-large'?'الرسالة الصوتية أكبر من الحد المدعوم (16 ميجابايت أو 15 دقيقة).':'تعذر تأكيد إرسال الرسالة الصوتية. حاول تسجيل رسالة جديدة قصيرة.';await sendWhatsApp(m.sender,note).catch(()=>{})}throw e}
     }else if(m.kind==='media'){
      if(!sendTelegramMedia)return;
      try{sent=await sendTelegramMedia(m.media,requestCaption(tag),m.sender,allowed)}
      catch(e){if(allowed.has(m.sender)){const note=e?.message==='media-size-unsupported'?'الملف أكبر من الحد الحالي (32 ميجابايت).':'تعذر تأكيد إرسال المرفق. حاول إرساله مرة أخرى.';await sendWhatsApp(m.sender,note).catch(()=>{})}throw e}
     }else{
      sent=await sendTelegram(requestCaption(tag,text));
     }
     routing.remember(tag,sent?.id);
     console.log(`[connect:${shortId}] wa->tg sent kind=${m.kind||'text'} tgMsgId=${sent?.id||'none'}`);
    },
    async sendWhatsApp(text,m){
     const route=resolveRoute(m.replyId,m.kind==='media'?m.media?.message:text);
     if(!route||!allowed.has(route.sender)){console.log(`[connect:${shortId}] tg->wa dropped reason=${!route?'no-route':'sender-not-allowed'} replyId=${m.replyId||'none'}`);return}
     if(m.kind==='media'){
      if(!sendWhatsAppMedia)return;
      try{await sendWhatsAppMedia(m.media,route.sender,route.text,allowed)}
      catch(e){if(allowed.has(route.sender)){const note=e?.message==='media-size-unsupported'?'تعذر نقل المرفق: أكبر من 32 ميجابايت أو حجمه غير معروف.':'تعذر تأكيد استلام المرفق من تيليجرام.';await sendWhatsApp(route.sender,note).catch(()=>{})}throw e}
      if(route.tag)routing.remember(route.tag,m.id);
      console.log(`[connect:${shortId}] tg->wa sent kind=media`);
      return;
     }
     if(!route.text)return;
     await sendWhatsApp(route.sender,route.text);
     if(route.tag)routing.remember(route.tag,m.id);
     console.log(`[connect:${shortId}] tg->wa sent kind=text`);
    },
    onError:code=>console.error(`[connect:${shortId}] relay-error=${code}`)
  });
  accounts.add(tg);accounts.add(wa);live.set(tenantId,true);
  return {
   fromWhatsApp(message){
    if(!active)return Promise.resolve('ignored');
    const m=incoming(message,allowed,start);
    if(!m){
     const k=message?.key||{};
     if(!k.fromMe)console.log(`[connect:${shortId}] wa-ignored jidType=${k.remoteJid?.endsWith('@lid')?'lid':k.remoteJid?.endsWith('@s.whatsapp.net')?'pn':'other'} hasAlt=${Boolean(k.remoteJidAlt)} tsOk=${Number(message?.messageTimestamp)>=start}`);
     return Promise.resolve('ignored');
    }
    if(m.kind==='voice'&&!sendTelegramVoice)return Promise.resolve('ignored');
    if(m.kind==='media'&&!sendTelegramMedia)return Promise.resolve('ignored');
    return track(relay.fromWhatsApp(m));
   },
   fromTelegram(event){
    if(!active)return Promise.resolve('ignored');
    const m=tgText(event,telegramPeerId,start);
    if(!m)return Promise.resolve('ignored');
    if(m.kind==='media'&&!sendWhatsAppMedia)return Promise.resolve('ignored');
    return track(relay.fromTelegram(m));
   },
   // A closed adapter cannot accept new messages; retain the account lock until queued work settles.
   close(){if(closing)return closing;active=false;closing=Promise.allSettled([...inFlight]).then(()=>{accounts.delete(tg);accounts.delete(wa);live.delete(tenantId)});return closing}
  }
 }};
}
module.exports={createRegistry};
