'use strict';
const {describeTelegramMedia}=require('./media.cjs');
const phoneJid = phone => {
  if (!/^[1-9][0-9]{7,14}$/.test(phone)) throw new Error('Expected international digits only');
  return phone + '@s.whatsapp.net';
};
function pn(jid) {
  return typeof jid === 'string' && /^[1-9][0-9]{7,14}(?::\d+)?@s\.whatsapp\.net$/.test(jid)
    ? jid.split('@')[0].split(':')[0] + '@s.whatsapp.net' : null;
}
function waText(msg, owner, since = 0) {
  const k = msg?.key;
  if (!k?.id || k.fromMe || !k.remoteJid || !Number.isFinite(Number(msg.messageTimestamp)) || Number(msg.messageTimestamp) < since) return null;
  if (!(pn(k.remoteJid) === owner || (/^[0-9]+(?::\d+)?@lid$/.test(k.remoteJid) && pn(k.remoteJidAlt) === owner))) return null;
  const text = msg.message?.conversation ?? msg.message?.extendedTextMessage?.text;
  return typeof text === 'string' && text.trim() ? {id:k.id, text} : null;
}
function tgText(event, botId, since = 0) {
  const m = event?.message;
  const ts = m?.date instanceof Date ? Math.floor(m.date.getTime()/1000) : Number(m?.date);
  if (!event.isPrivate || m?.out || event.isGroup || !m?.id || !Number.isFinite(ts) || ts < since || String(m.senderId) !== String(botId) || String(m.chatId) !== String(botId)) return null;
  const replyId=m?.replyTo?.replyToMsgId;
  if(m.noforwards||m.media?.ttlSeconds)return null;
  const media=describeTelegramMedia(m);
  if(media)return {id:String(m.id),kind:media.kind==='voice'?'voice':'media',media:m,...(replyId!=null?{replyId:String(replyId)}:{})};
  return typeof m.message === 'string' && m.message.trim() ? {id:String(m.id), text:m.message,...(replyId!=null?{replyId:String(replyId)}:{})} : null;
}
function createRelay({sendTelegram, sendWhatsApp, maxPending=32, maxSeen=1024, onError=()=>{}}) {
  const seen = new Set();
  let queue = Promise.resolve(), pending = 0;
  function relay(direction, message) {
    if (!message) return Promise.resolve('ignored');
    const key = direction + ':' + message.id;
    if (seen.has(key)) return Promise.resolve('duplicate');
    if (pending >= maxPending) {onError('queue-full'); return Promise.resolve('full');}
    seen.add(key);
    while (seen.size > maxSeen) seen.delete(seen.values().next().value);
    pending++;
    const work = queue.then(async () => {
      try {
        await (direction === 'wa' ? sendTelegram : sendWhatsApp)(message.text,message);
        return 'sent';
      } catch {
        onError('delivery-uncertain');
        return 'uncertain'; // No automatic retries: a remote send may already have succeeded.
      } finally {pending--;}
    });
    queue = work.catch(()=>{});
    return work;
  }
  return {fromWhatsApp:m=>relay('wa',m), fromTelegram:m=>relay('tg',m)};
}
module.exports={phoneJid,pn,waText,tgText,createRelay};
