'use strict';
const {File}=require('node:buffer');
const {describeTelegramMedia}=require('./media.cjs');
const MAX_VOICE_BYTES=16*1024*1024;
const MAX_VOICE_SECONDS=15*60;
function isOggOpus(data){
 return Buffer.isBuffer(data)&&data.length>=32&&data.subarray(0,4).toString()==='OggS'&&data.subarray(0,128).includes(Buffer.from('OpusHead'));
}
// Telegram voice notes arrive as Ogg/Opus documents carrying the voice attribute.
function describeTelegramVoice(message){
 const d=describeTelegramMedia(message);
 return d&&d.kind==='voice'?d:null;
}
// Any WhatsApp audio is audio, push-to-talk or not, and an audio document is audio too.
// Dropping the ones that are not ptt is what made forwarded voice notes disappear.
function describeVoice(message){
 const direct=message?.message?.audioMessage;
 const doc=message?.message?.documentWithCaptionMessage?.message?.documentMessage??message?.message?.documentMessage;
 const audio=direct??doc;
 if(!audio||audio.viewOnce===true)return null;
 const mime=typeof audio.mimetype==='string'?audio.mimetype.toLowerCase():'';
 if(!direct&&!(mime.startsWith('audio/')||mime==='video/ogg'))return null;
 const seconds=Number(audio.seconds??0),length=Number(audio.fileLength??0);
 return {ptt:direct?audio.ptt===true:false,seconds,length,mime:mime||'audio/ogg',name:audio.fileName};
}
async function readVoice(stream,max=MAX_VOICE_BYTES,timeout=60000){
 const chunks=[];let size=0;
 const timer=setTimeout(()=>stream.destroy(Error('voice-download-timeout')),timeout);timer.unref?.();
 try{
  for await(const chunk of stream){
   const buf=Buffer.from(chunk);size+=buf.length;
   if(size>max)throw Error('voice-too-large');
   chunks.push(buf);
  }
  const data=Buffer.concat(chunks,size);
  if(!data.length)throw Error('voice-empty');
  return data;
 }finally{clearTimeout(timer);stream.destroy();}
}
async function forwardVoice({message,download,sendFile,peer,makeAudioAttribute,captionPrefix,onKind=()=>{}}){
 const d=describeVoice(message);
 if(!d)throw Error('voice-invalid');
 if(!Number.isFinite(d.length)||d.length<0||d.length>MAX_VOICE_BYTES||
    !Number.isFinite(d.seconds)||d.seconds<0||d.seconds>MAX_VOICE_SECONDS)throw Error('voice-too-large');
 const stream=await download(message);
 const bytes=await readVoice(stream);
 // A named in-memory File is uploaded fresh: Telegram never sees a forward of his original.
 const voice=d.ptt&&isOggOpus(bytes);
 const name=voice?'voice.ogg':(typeof d.name==='string'&&d.name?d.name:(d.mime==='audio/mpeg'?'audio.mp3':'audio.ogg'));
 const file=new File([bytes],name,{type:d.mime});
 const attributes=voice&&makeAudioAttribute?[makeAudioAttribute(Math.floor(d.seconds))]:undefined;
 onKind(voice?'voice':'audio');
 return sendFile(peer,{file,voiceNote:voice,forceDocument:false,workers:1,...(captionPrefix?{caption:captionPrefix,parseMode:undefined}:{}),...(attributes?{attributes}:{})});
}
async function forwardTelegramVoice({message,download,send,target}){
 const d=describeTelegramVoice(message);
 if(!d)throw Error('voice-invalid');
 if(!Number.isFinite(d.length)||d.length<=0||d.length>MAX_VOICE_BYTES)throw Error('voice-too-large');
 if(!Number.isFinite(d.seconds)||d.seconds<0||d.seconds>MAX_VOICE_SECONDS)throw Error('voice-too-large');
 const bytes=await download(message);
 if(!Buffer.isBuffer(bytes)||!bytes.length)throw Error('voice-empty');
 if(bytes.length>MAX_VOICE_BYTES)throw Error('voice-too-large');
 // WhatsApp push-to-talk only plays Ogg/Opus; anything else still arrives as a document.
 return isOggOpus(bytes)
  ?send(target,{audio:bytes,mimetype:'audio/ogg; codecs=opus',ptt:true})
  :send(target,{document:bytes,mimetype:d.mime,fileName:d.name});
}
module.exports={describeVoice,describeTelegramVoice,isOggOpus,readVoice,forwardVoice,forwardTelegramVoice,MAX_VOICE_BYTES,MAX_VOICE_SECONDS};
