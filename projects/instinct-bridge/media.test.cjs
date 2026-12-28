'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),{Readable}=require('node:stream');
const {describeWhatsAppMedia,describeTelegramMedia,forwardWhatsAppMedia,forwardTelegramMedia,readMedia,MAX_MEDIA_BYTES}=require('./media.cjs');
const {incoming}=require('./number-routing.cjs'),{tgText}=require('./relay.cjs');
const jid='15550101010@s.whatsapp.net',allow={has:j=>j===jid};
const wa=(message,key={})=>({message,key:{id:'m1',remoteJid:jid,...key},messageTimestamp:100});
const tg=(media,extra={})=>({isPrivate:true,message:{id:1,senderId:'99',chatId:'99',date:100,message:'caption',media,...extra}});
const buf=Buffer.from('sample attachment bytes');
test('WhatsApp media filters sender, groups, view-once, and preserves documents with captions',()=>{
 const pic=wa({imageMessage:{mimetype:'image/jpeg',fileLength:buf.length,caption:'hi'}});
 a.equal(incoming(pic,allow).kind,'media');a.equal(incoming({...pic,key:{id:'1',remoteJid:'1@g.us',remoteJidAlt:jid}},allow),null);
 a.equal(incoming(wa({imageMessage:{viewOnce:true}}),allow),null);
 a.equal(incoming(wa({viewOnceMessage:{message:{imageMessage:{}}}}),allow),null);
 const doc=wa({documentWithCaptionMessage:{message:{documentMessage:{mimetype:'application/pdf',fileName:'../report.pdf',caption:'notes',fileLength:10}}}});
 a.deepEqual(describeWhatsAppMedia(doc),{kind:'document',name:'report.pdf',mime:'application/pdf',length:10,caption:'notes'});
});
test('WhatsApp to Telegram preserves bytes, captions and appropriate media mode',async()=>{
 for(const [key,mime,expectedDoc] of [['imageMessage','image/png',false],['videoMessage','video/mp4',false],['documentMessage','application/pdf',true]]){
  const input=wa({[key]:{mimetype:mime,fileName:'file.pdf',caption:'orig',fileLength:buf.length}});
  let out;
  await forwardWhatsAppMedia({message:input,download:async()=>Readable.from([buf]),peer:'instinct',sendFile:async(p,o)=>{out={p,o};return{id:4}}});
  a.equal(out.p,'instinct');a.equal(out.o.forceDocument,expectedDoc);a.equal(out.o.caption,'orig');a.deepEqual(Buffer.from(await out.o.file.arrayBuffer()),buf);
 }
});
test('Telegram to WhatsApp supports photo, MP4, docs, voice and reply correlation',async()=>{
 const cases=[
  [{className:'MessageMediaPhoto',photo:{sizes:[{size:buf.length}]}},'image','image/jpeg'],
  [{className:'MessageMediaDocument',document:{size:buf.length,mimeType:'video/mp4'}},'video','video/mp4'],
  [{className:'MessageMediaDocument',document:{size:buf.length,mimeType:'application/pdf',attributes:[{className:'DocumentAttributeFilename',fileName:'report.pdf'}]}},'document','application/pdf'],
  [{className:'MessageMediaDocument',document:{size:buf.length,mimeType:'audio/ogg',attributes:[{className:'DocumentAttributeAudio',voice:true}]}},'audio','audio/ogg; codecs=opus']
 ];
 for(const [media,key,mime] of cases){
  const event=tg(media,{replyTo:{replyToMsgId:7}});const p=tgText(event,99);a.equal(p.kind,key==='audio'?'voice':'media');a.equal(p.replyId,'7');
  let out;await forwardTelegramMedia({message:p.media,download:async()=>buf,target:jid,send:async(j,c)=>{out={j,c}}});
  a.equal(out.j,jid);a.equal(out.c.mimetype,mime);a.deepEqual(out.c[key],buf);
  if(key==='document')a.equal(out.c.fileName,'report.pdf');
  if(key==='audio')a.equal(out.c.ptt,true);
  else a.equal(out.c.caption,'caption');
 }
});
test('oversized and unknown-size Telegram files never download or upload',async()=>{
 const no=()=>{throw Error('must not call')};
 for(const size of [0,MAX_MEDIA_BYTES+1]){
  const m=tg({className:'MessageMediaDocument',document:{size,mimeType:'application/pdf'}}).message;
  await a.rejects(()=>forwardTelegramMedia({message:m,download:no,send:no}),/media-size-unsupported/);
 }
 await a.rejects(()=>readMedia(Readable.from([Buffer.alloc(8),Buffer.alloc(8)]),10),/media-size-unsupported/);
 const big=wa({documentMessage:{fileLength:MAX_MEDIA_BYTES+1}});
 await a.rejects(()=>forwardWhatsAppMedia({message:big,download:no,sendFile:no}),/media-size-unsupported/);
});
test('protected Telegram media and stickers not downloaded',()=>{
 a.equal(describeTelegramMedia(tg({className:'MessageMediaPhoto',ttlSeconds:10,photo:{sizes:[{size:12}]}}).message),null);
 a.equal(tgText(tg({className:'MessageMediaPhoto',ttlSeconds:10,photo:{sizes:[{size:12}]}}),99),null);
 a.equal(describeTelegramMedia(tg({className:'MessageMediaDocument',document:{size:12,attributes:[{className:'DocumentAttributeSticker'}]}}).message),null);
});
