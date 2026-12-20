'use strict';
const {pn}=require('./relay.cjs');
const {describeVoice}=require('./voice.cjs');
const {describeWhatsAppMedia}=require('./media.cjs');
// Only provider-authenticated direct chats can nominate a sender.
function incoming(msg,allowlist,since=0){
 const k=msg?.key;
 if(!k?.id||k.fromMe||!Number.isFinite(Number(msg.messageTimestamp))||Number(msg.messageTimestamp)<since)return null;
 const sender=pn(k.remoteJid)||(/^[0-9]+(?::\d+)?@lid$/.test(k.remoteJid||'')?pn(k.remoteJidAlt):null);
 if(!sender||!allowlist.has(sender))return null;
 const text=msg.message?.conversation??msg.message?.extendedTextMessage?.text;
 if(typeof text==='string'&&text.trim())return {id:k.id,text,sender};
 if(describeVoice(msg))return {id:k.id,kind:'voice',media:msg,sender};
 if(describeWhatsAppMedia(msg))return {id:k.id,kind:'media',media:msg,sender};
 return null;
}
// Telegram replies have reliable routing only when the provider supplies a reply ID.
// Never infer the addressee from message text, model output, timing, or the last sender.
function createRouting({owner,allowlist,max=1024}){
 const requests=new Map();
 return {
  remember(messageId,sender){if(messageId==null||!allowlist.has(sender))return;requests.set(String(messageId),sender);while(requests.size>max)requests.delete(requests.keys().next().value)},
  destination(replyId){if(replyId==null)return owner;const sender=requests.get(String(replyId));return sender&&allowlist.has(sender)?sender:owner}
 };
}
module.exports={incoming,createRouting};
