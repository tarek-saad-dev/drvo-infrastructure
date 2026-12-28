'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),{Readable}=require('node:stream');
const {describeVoice,readVoice,forwardVoice,MAX_VOICE_BYTES}=require('./voice.cjs');
const {incoming}=require('./number-routing.cjs'),{createRelay}=require('./relay.cjs'),{describeWhatsAppMedia}=require('./media.cjs');
const jid='15550101010@s.whatsapp.net';
const msg=(audio={},k={})=>({key:{id:'voice1',remoteJid:jid,...k},messageTimestamp:100,message:{audioMessage:{ptt:true,seconds:12,fileLength:100,...audio}}});
const bytes=Buffer.concat([Buffer.from('OggS'),Buffer.alloc(23),Buffer.from('OpusHead'),Buffer.alloc(32)]);
const allow={has:j=>j===jid};
test('accept only authorized regular WhatsApp voice notes',()=>{
 a.equal(incoming(msg(),allow,99).kind,'voice');
 a.equal(incoming(msg({}, {remoteJid:'123@g.us',remoteJidAlt:jid}),allow),null);
 a.equal(incoming(msg({}, {remoteJid:'15550101012@s.whatsapp.net'}),allow),null);
 a.equal(incoming(msg({viewOnce:true}),allow),null);
 a.equal(incoming(msg({ptt:false}),allow).kind,'voice');
 a.equal(describeVoice(msg({ptt:false})).ptt,false);
 a.equal(incoming(msg(),allow,101),null);
});
test('forwards original bytes as a Telegram voice note, not a document',async()=>{
 let actual;
 const sent=await forwardVoice({message:msg(),download:async()=>Readable.from([bytes.subarray(0,10),bytes.subarray(10)]),peer:'instinct',makeAudioAttribute:d=>({duration:d,voice:true}),sendFile:async (peer,options)=>{actual={peer,options};return {id:9}}});
 a.equal(sent.id,9);a.equal(actual.peer,'instinct');a.equal(actual.options.voiceNote,true);a.equal(actual.options.forceDocument,false);a.equal(actual.options.file.name,'voice.ogg');a.deepEqual(Buffer.from(await actual.options.file.arrayBuffer()),bytes);a.deepEqual(actual.options.attributes,[{duration:12,voice:true}]);
});
test('rejects oversized, invalid and view-once audio without upload',async()=>{
 const rejectUpload=()=>{throw Error('must-not-upload')};
 await a.rejects(()=>forwardVoice({message:msg({fileLength:MAX_VOICE_BYTES+1}),download:rejectUpload,sendFile:rejectUpload}),/voice-too-large/);
 await a.rejects(()=>readVoice(Readable.from([Buffer.alloc(10),Buffer.alloc(10)]),12),/voice-too-large/);
 await a.rejects(()=>readVoice(Readable.from([Buffer.alloc(0)]),32),/voice-empty/);
 a.equal(describeVoice(msg({viewOnce:true})),null);
});
test('queued voice payload reaches the adapter and is deduplicated',async()=>{
 const input=incoming(msg(),allow);let count=0;
 const relay=createRelay({sendTelegram:async(_text,m)=>{a.equal(m.kind,'voice');a.equal(m.media,input.media);count++},sendWhatsApp:async()=>{}});
 a.equal(await relay.fromWhatsApp(input),'sent');a.equal(await relay.fromWhatsApp(input),'duplicate');a.equal(count,1);
});
const {describeTelegramVoice,forwardTelegramVoice}=require('./voice.cjs');
const {tgText}=require('./relay.cjs');
const voiceDoc=(extra={},doc={})=>({isPrivate:true,message:{id:5,senderId:'99',chatId:'99',date:100,message:'',media:{className:'MessageMediaDocument',document:{size:bytes.length,mimeType:'audio/ogg',attributes:[{className:'DocumentAttributeAudio',voice:true,duration:7}],...doc}},...extra}});
test('a Telegram voice note is recognised as voice, not plain media',()=>{
 a.equal(tgText(voiceDoc(),99).kind,'voice');
 a.equal(describeTelegramVoice(voiceDoc().message).seconds,7);
 a.equal(describeTelegramVoice(voiceDoc({},{mimeType:'audio/mpeg'}).message),null);
 a.equal(describeTelegramVoice(voiceDoc({},{attributes:[{className:'DocumentAttributeAudio',voice:false}]}).message),null);
});
test('forwards a Telegram voice note to WhatsApp as push-to-talk audio',async()=>{
 let actual;
 await forwardTelegramVoice({message:voiceDoc().message,target:jid,download:async()=>bytes,send:async(target,content)=>{actual={target,content}}});
 a.equal(actual.target,jid);a.equal(actual.content.ptt,true);a.equal(actual.content.mimetype,'audio/ogg; codecs=opus');a.deepEqual(actual.content.audio,bytes);
});
test('a Telegram voice note that is not Ogg/Opus still arrives, as a document',async()=>{
 let actual;
 await forwardTelegramVoice({message:voiceDoc().message,target:jid,download:async()=>Buffer.from('not-opus-audio'),send:async(target,content)=>{actual={target,content}}});
 a.equal(actual.content.ptt,undefined);a.deepEqual(actual.content.document,Buffer.from('not-opus-audio'));a.equal(actual.content.fileName,'voice.ogg');
});
test('Telegram voice notes over the limit never download or upload',async()=>{
 const no=()=>{throw Error('must-not-call')};
 await a.rejects(()=>forwardTelegramVoice({message:voiceDoc({},{size:MAX_VOICE_BYTES+1}).message,target:jid,download:no,send:no}),/voice-too-large/);
 await a.rejects(()=>forwardTelegramVoice({message:voiceDoc({},{size:0}).message,target:jid,download:no,send:no}),/voice-too-large/);
 await a.rejects(()=>forwardTelegramVoice({message:voiceDoc({},{attributes:[{className:'DocumentAttributeAudio',voice:true,duration:15*60+1}]}).message,target:jid,download:no,send:no}),/voice-too-large/);
 await a.rejects(()=>forwardTelegramVoice({message:voiceDoc().message,target:jid,download:async()=>Buffer.alloc(MAX_VOICE_BYTES+1),send:no}),/voice-too-large/);
});
test('a forwarded WhatsApp voice note is still a voice note, and non-ptt audio still arrives as audio',async()=>{
 const forwarded={key:{id:'v2',remoteJid:jid},messageTimestamp:100,message:{audioMessage:{ptt:true,seconds:9,fileLength:bytes.length,mimetype:'audio/ogg; codecs=opus',contextInfo:{isForwarded:true,forwardingScore:1}}}};
 a.equal(incoming(forwarded,allow).kind,'voice');
 let sent;
 await forwardVoice({message:forwarded,download:async()=>Readable.from([bytes]),peer:'instinct',makeAudioAttribute:d=>({duration:d,voice:true}),sendFile:async(_p,o)=>{sent=o;return{id:1}}});
 a.equal(sent.voiceNote,true);a.equal(sent.file.name,'voice.ogg');
 const plain={key:{id:'v3',remoteJid:jid},messageTimestamp:100,message:{audioMessage:{ptt:false,seconds:4,fileLength:bytes.length,mimetype:'audio/mpeg'}}};
 a.equal(incoming(plain,allow).kind,'voice');
 await forwardVoice({message:plain,download:async()=>Readable.from([bytes]),peer:'instinct',sendFile:async(_p,o)=>{sent=o;return{id:2}}});
 a.equal(sent.voiceNote,false);a.equal(sent.file.type,'audio/mpeg');a.equal(sent.forceDocument,false);
 const doc={key:{id:'v4',remoteJid:jid},messageTimestamp:100,message:{documentWithCaptionMessage:{message:{documentMessage:{mimetype:'audio/ogg',fileLength:bytes.length,fileName:'note.ogg',caption:'ملف الصوت اهو'}}}}};
 a.equal(incoming(doc,allow).kind,'voice');
 a.equal(describeWhatsAppMedia(doc).kind,'document'); // audio wins the classification, not the generic document path
});
