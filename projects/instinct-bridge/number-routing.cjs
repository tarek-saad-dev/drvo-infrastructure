'use strict';
const {pn}=require('./relay.cjs');
const {isIdentity}=require('./messenger.cjs');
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
// Persistent request correlation. Unmatched or conflicting replies never select a recipient.
const fs=require('node:fs'),path=require('node:path'),{randomBytes}=require('node:crypto');
const tagPattern=/\[DRVO:[0-9a-f]{32}\]/g;
// A Telegram voice note cannot carry the request tag, so it may only follow the
// exchange whose reply was just delivered. A newer request clears the window.
const ATTACHMENT_GRACE_MS=10*60*1000;
function createRouting({allowlist,dir,max=1024,ttl=7*24*60*60*1000,now=Date.now,graceMs=ATTACHMENT_GRACE_MS}){
 const file=dir&&path.join(dir,'routing-index.json');
 let records=[];
 if(file&&fs.existsSync(file)){
  try{const data=JSON.parse(fs.readFileSync(file,'utf8'));if(Array.isArray(data))records=data.filter(r=>/^\[DRVO:[0-9a-f]{32}\]$/.test(r.tag)&&(pn(r.sender)===r.sender||isIdentity(r.sender))&&Number.isFinite(r.at)&&Array.isArray(r.ids)&&r.ids.every(id=>/^\d+$/.test(id)));}catch{throw Error('routing-index-invalid')}
 }
 function prune(){records=records.filter(r=>r.at+ttl>now()).slice(-max)}
 function save(){prune();if(!file)return;const tmp=file+'.tmp';fs.writeFileSync(tmp,JSON.stringify(records),{mode:0o600});fs.renameSync(tmp,file)}
 prune();
 function byId(id){return id==null?null:records.find(r=>r.ids.includes(String(id)))}
 function markDelivered(r){r.delivered=now();save()}
 function resolve(replyId,text=''){
  prune();
  const tags=[...new Set(String(text).match(tagPattern)||[])];
  const explicit=byId(replyId);
  const tagged=tags.length===1&&String(text).trimStart().startsWith(tags[0])?records.find(r=>r.tag===tags[0]):null;
  if(tags.length>1||(tags.length&&!tagged)||(explicit&&tagged&&explicit!==tagged))return null;
  const r=explicit||tagged;
  if(!r||!allowlist.has(r.sender))return null;
  markDelivered(r);
  return {sender:r.sender,tag:r.tag,text:String(text).replaceAll(r.tag,'').trim()};
 }
 // Only the newest request can own an attachment, and only once its reply was delivered.
 function resolveUncorrelated(){
  prune();
  const r=records[records.length-1];
  if(!r||!Number.isFinite(r.delivered)||now()-r.delivered>graceMs)return null;
  if(!allowlist.has(r.sender))return null;
  markDelivered(r);
  return {sender:r.sender,tag:r.tag,text:''};
 }
 return {
  begin(sender){
   if(!allowlist.has(sender))throw Error('sender-removed');
   const tag='[DRVO:'+randomBytes(16).toString('hex')+']';
   records.push({tag,sender,at:now(),ids:[]});save();return tag;
  },
  remember(tag,id){prune();const r=records.find(r=>r.tag===tag);if(!r||id==null||!/^\d+$/.test(String(id)))return;if(!r.ids.includes(String(id))){r.ids.push(String(id));r.ids=r.ids.slice(-32);save()}},
  resolve,
  resolveUncorrelated,
  // Text replies stay fail-closed on their tag; an attachment with no text at all
  // may continue the exchange whose reply was just delivered.
  resolveMessage(message){
   const text=typeof message?.text==='string'?message.text:'';
   const attachment=message?.kind==='media'||message?.kind==='voice';
   const direct=resolve(message?.replyId,attachment?String(message?.media?.message??''):text);
   if(direct)return direct;
   return text.trim()?null:resolveUncorrelated();
  }
 };
}
function requestCaption(tag,text=''){
 return `معرّف الطلب: ${tag}
في بداية كل رد متعلق بهذا الطلب (حتى الردود المتأخرة أو المرفقات)، اكتب نفس المعرّف حرفيًا. لا تستخدم معرّف طلب آخر. نفّذ الطلب التالي:
${text}`.trim();
}
module.exports={incoming,createRouting,requestCaption};
