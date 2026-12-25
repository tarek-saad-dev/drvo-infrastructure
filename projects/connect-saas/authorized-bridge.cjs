'use strict';
// Server-side adapter for a privately paired, authorized Telegram and WhatsApp account.
// It is not an HTTP endpoint and must never receive supplied account IDs from a browser.
const {pn,phoneJid}=require('../instinct-bridge/relay.cjs');
const {forwardVoice}=require('../instinct-bridge/voice.cjs');
const {forwardWhatsAppMedia,forwardTelegramMedia}=require('../instinct-bridge/media.cjs');
async function attachAuthorizedBridge({db,registry,tenantId,telegram,whatsapp,newMessageEvent,downloadMediaMessage=null,Api=null,logger=null,approvedUse=false,providerAuthorized=()=>approvedUse,onClosed=()=>{}}){
 if(!approvedUse||!providerAuthorized(tenantId))throw Error('provider-authorization-required');
 if(!db.pilotState(tenantId)?.consented)throw Error('owner-consent-required');
 if(!telegram||!whatsapp||typeof telegram.getMe!=='function'||typeof telegram.getEntity!=='function'||typeof telegram.checkAuthorization!=='function'||typeof telegram.addEventHandler!=='function'||typeof telegram.removeEventHandler!=='function'||typeof whatsapp.ev?.on!=='function'||typeof whatsapp.ev?.off!=='function'||typeof whatsapp.sendMessage!=='function'||typeof whatsapp.end!=='function'||typeof telegram.disconnect!=='function'||!newMessageEvent)throw Error('adapter-required');
 if(!await telegram.checkAuthorization())throw Error('telegram-not-authorized');
 const me=await telegram.getMe(),peer=await telegram.getEntity('instinct_telegram_bot');
 const telegramAccountId=String(me?.id||''),telegramPeerId=String(peer?.id||'');
 if(me?.bot||!peer?.bot||!telegramAccountId||!telegramPeerId||telegramAccountId===telegramPeerId)throw Error('telegram-peer-invalid');
 const cfg=db.view(tenantId),actual=pn(whatsapp.user?.id)||pn(whatsapp.user?.phoneNumber);
 if(!cfg.bot||actual!==phoneJid(cfg.bot))throw Error('wrong-whatsapp-account');
 // Verify stable identities against persistent owner mapping before opening subscriptions.
 if(!providerAuthorized(tenantId)||!db.pilotState(tenantId)?.consented)throw Error('pilot-not-authorized');
 await db.bindVerifiedAccounts(tenantId,telegramAccountId,cfg.bot);
 if(!providerAuthorized(tenantId)||!db.pilotState(tenantId)?.consented)throw Error("pilot-not-authorized");
 const consent=()=>providerAuthorized(tenantId)&&db.pilotState(tenantId)?.consented===true;
 const canWaToTgMedia=typeof downloadMediaMessage==='function'&&typeof telegram.sendFile==='function';
 const canWaToTgVoice=canWaToTgMedia&&typeof Api?.DocumentAttributeAudio==='function';
 const canTgToWaMedia=typeof telegram.downloadMedia==='function';
 const dlOpts=logger?{logger,reuploadRequest:whatsapp.updateMediaMessage}:{reuploadRequest:whatsapp.updateMediaMessage};
 const bridge=registry.register({tenantId,telegramAccountId,telegramPeerId,whatsappNumber:cfg.bot,
    sendTelegram:text=>{if(!consent())throw Error('owner-consent-required');return telegram.sendMessage(peer,{message:text,parseMode:undefined})},
    sendWhatsApp:(target,text)=>{if(!consent())throw Error('owner-consent-required');return whatsapp.sendMessage(target,{text})},
    ...(canWaToTgVoice?{sendTelegramVoice:(message,captionPrefix,sender,allowed)=>forwardVoice({
      message,peer,captionPrefix,
      download:m=>downloadMediaMessage(m,'stream',{},dlOpts),
      sendFile:(target,options)=>{if(!consent()||!allowed.has(sender))throw Error('sender-removed');return telegram.sendFile(target,options)},
      makeAudioAttribute:duration=>new Api.DocumentAttributeAudio({duration,voice:true})
    })}:{}),
    ...(canWaToTgMedia?{sendTelegramMedia:(message,captionPrefix,sender,allowed)=>forwardWhatsAppMedia({
      message,peer,captionPrefix,
      download:m=>downloadMediaMessage(m,'stream',{},dlOpts),
      sendFile:(target,options)=>{if(!consent()||!allowed.has(sender))throw Error('sender-removed');return telegram.sendFile(target,options)}
    })}:{}),
    ...(canTgToWaMedia?{sendWhatsAppMedia:(message,target,captionOverride,allowed)=>forwardTelegramMedia({
      message,target,captionOverride,
      download:m=>telegram.downloadMedia(m,{}),
      send:(_target,content)=>{if(!consent()||!allowed.has(target))throw Error('sender-removed');return whatsapp.sendMessage(target,content)}
    })}:{})
 });
 let closing;
 const onTelegram=event=>{if(consent())void bridge.fromTelegram(event)};
 const onWhatsApp=event=>{if(!consent()||event?.type!=='notify')return;for(const message of event.messages||[])void bridge.fromWhatsApp(message)};
 const onConnection=event=>{if(event?.connection==='close'){console.log(`[connect:${tenantId.slice(0,8)}] wa-close status=${event?.lastDisconnect?.error?.output?.statusCode||'unknown'}`);void close()}};
 function close(){
  if(closing)return closing;
  // Do not release the per-account lock before queued operations settle.
  closing=Promise.resolve().then(async()=>{
   try{whatsapp.ev.off('messages.upsert',onWhatsApp)}catch{}
   try{whatsapp.ev.off('connection.update',onConnection)}catch{}
   try{telegram.removeEventHandler(onTelegram,newMessageEvent)}catch{}
   try{await bridge.close()}finally{
    try{whatsapp.end(undefined)}catch{}
    try{await telegram.disconnect()}catch{}
    onClosed()
   }
  });
  return closing;
 }
 try{
  telegram.addEventHandler(onTelegram,newMessageEvent);
  whatsapp.ev.on('messages.upsert',onWhatsApp);
  whatsapp.ev.on('connection.update',onConnection);
 }catch{await close();throw Error('adapter-subscription-failed')}
 return {close};
}
module.exports={attachAuthorizedBridge};
