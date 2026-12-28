'use strict';
const {File}=require('node:buffer');
const MAX_MEDIA_BYTES=32*1024*1024;
const mimeType=v=>typeof v==='string'&&/^[a-z0-9!#$&^_.+-]+\/[a-z0-9!#$&^_.+-]+$/i.test(v)?v.toLowerCase():'application/octet-stream';
function safeName(v,fallback){
 if(typeof v!=='string')return fallback;
 const clean=v.split(/[\\/]/).pop().replace(/[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/g,'').trim().slice(0,180);
 return clean&&clean!=='.'&&clean!=='..'?clean:fallback;
}
const caption=v=>typeof v==='string'?v:'';
function describeWhatsAppMedia(msg){
 const m=msg?.message;
 if(!m||m.viewOnceMessage||m.viewOnceMessageV2||m.viewOnceMessageV2Extension||m.ephemeralMessage)return null;
 const doc=m.documentMessage??m.documentWithCaptionMessage?.message?.documentMessage;
 const a=m.imageMessage??m.videoMessage??doc;
 if(!a||a.viewOnce||a.gifPlayback)return null;
 const kind=m.imageMessage?'image':m.videoMessage?'video':'document';
 const mime=mimeType(a.mimetype);
 const type=kind==='image'&&['image/jpeg','image/png','image/webp'].includes(mime)?kind:kind==='video'&&mime==='video/mp4'?kind:'document';
 const defaultName=kind==='image'?(mime==='image/png'?'image.png':mime==='image/webp'?'image.webp':'image.jpg'):kind==='video'?'video.mp4':'file';
 return {kind:type,name:safeName(a.fileName,defaultName),mime,length:Number(a.fileLength??0),caption:caption(a.caption)};
}
function describeTelegramMedia(m){
 const md=m?.media;
 if(!md||m.noforwards||md.ttlSeconds||md.spoiler)return null;
 if(md.className==='MessageMediaPhoto'&&md.photo){
  const sizes=md.photo.sizes||[];
  const length=Math.max(0,...sizes.flatMap(s=>[Number(s.size??0),...(s.sizes||[]).map(Number)]));
  return {kind:'image',name:'image.jpg',mime:'image/jpeg',length,caption:caption(m.message)};
 }
 if(md.className==='MessageMediaDocument'&&md.document){
  const d=md.document,attrs=d.attributes||[];
  if(attrs.some(x=>['DocumentAttributeSticker','DocumentAttributeAnimated','DocumentAttributeCustomEmoji'].includes(x.className)))return null;
  const mime=mimeType(d.mimeType),audio=attrs.find(x=>x.className==='DocumentAttributeAudio'&&x.voice===true);
  const kind=audio&&mime==='audio/ogg'?'voice':mime==='video/mp4'?'video':['image/jpeg','image/png','image/webp'].includes(mime)?'image':'document';
  return {kind,name:safeName(attrs.find(x=>x.className==='DocumentAttributeFilename')?.fileName,kind==='video'?'video.mp4':kind==='image'?'image.jpg':kind==='voice'?'voice.ogg':'file'),mime,length:Number(d.size??0),...(kind==='voice'?{seconds:Number(audio.duration??0)}:{}),caption:caption(m.message)};
 }
 return null;
}
function checkLength(n,requireKnown=false){
 if(!Number.isFinite(n)||n<0||n>MAX_MEDIA_BYTES||(requireKnown&&n===0))throw Error('media-size-unsupported');
}
async function readMedia(stream,limit=MAX_MEDIA_BYTES,timeout=90000){
 let size=0;const chunks=[];
 const timer=setTimeout(()=>stream.destroy(Error('media-download-timeout')),timeout);timer.unref?.();
 try{
  for await(const chunk of stream){const b=Buffer.from(chunk);size+=b.length;if(size>limit)throw Error('media-size-unsupported');chunks.push(b)}
  if(!size)throw Error('media-empty');
  return Buffer.concat(chunks,size);
 }finally{clearTimeout(timer);stream.destroy()}
}
async function forwardWhatsAppMedia({message,download,sendFile,peer,captionPrefix,onKind=()=>{}}){
 const d=describeWhatsAppMedia(message);if(!d)throw Error('media-invalid');checkLength(d.length);
 const bytes=await readMedia(await download(message));
 onKind(d.kind);
 return sendFile(peer,{file:new File([bytes],d.name,{type:d.mime}),forceDocument:d.kind==='document',supportsStreaming:d.kind==='video',caption:captionPrefix?[captionPrefix,d.caption].filter(Boolean).join("\n"):d.caption,parseMode:undefined,workers:1});
}
async function forwardTelegramMedia({message,download,send,target,captionOverride}){
 const d=describeTelegramMedia(message);if(!d)throw Error('media-invalid');checkLength(d.length,true);
 const bytes=await download(message);
 if(!Buffer.isBuffer(bytes)||!bytes.length)throw Error('media-empty');checkLength(bytes.length,true);
 const content=d.kind==='image'?{image:bytes,mimetype:d.mime,caption:captionOverride??d.caption}:d.kind==='video'?{video:bytes,mimetype:d.mime,caption:captionOverride??d.caption}:d.kind==='voice'?{audio:bytes,mimetype:'audio/ogg; codecs=opus',ptt:true}:{document:bytes,mimetype:d.mime,fileName:d.name,caption:captionOverride??d.caption};
 return send(target,content);
}
module.exports={describeWhatsAppMedia,describeTelegramMedia,readMedia,forwardWhatsAppMedia,forwardTelegramMedia,MAX_MEDIA_BYTES,safeName};
