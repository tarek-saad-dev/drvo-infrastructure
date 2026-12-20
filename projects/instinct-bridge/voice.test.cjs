'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),{Readable}=require('node:stream');
const {describeVoice,readVoice,forwardVoice,MAX_VOICE_BYTES}=require('./voice.cjs');
const {incoming}=require('./number-routing.cjs'),{createRelay}=require('./relay.cjs');
const jid='15550101010@s.whatsapp.net';
const msg=(audio={},k={})=>({key:{id:'voice1',remoteJid:jid,...k},messageTimestamp:100,message:{audioMessage:{ptt:true,seconds:12,fileLength:100,...audio}}});
const bytes=Buffer.concat([Buffer.from('OggS'),Buffer.alloc(23),Buffer.from('OpusHead'),Buffer.alloc(32)]);
const allow={has:j=>j===jid};
test('accept only authorized regular WhatsApp voice notes',()=>{
 a.equal(incoming(msg(),allow,99).kind,'voice');
 a.equal(incoming(msg({}, {remoteJid:'123@g.us',remoteJidAlt:jid}),allow),null);
 a.equal(incoming(msg({}, {remoteJid:'15550101012@s.whatsapp.net'}),allow),null);
 a.equal(incoming(msg({viewOnce:true}),allow),null);
 a.equal(incoming(msg({ptt:false}),allow),null);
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
 await a.rejects(()=>readVoice(Readable.from([Buffer.from('invalid')]),32),/voice-format-unsupported/);
 a.equal(describeVoice(msg({viewOnce:true})),null);
});
test('queued voice payload reaches the adapter and is deduplicated',async()=>{
 const input=incoming(msg(),allow);let count=0;
 const relay=createRelay({sendTelegram:async(_text,m)=>{a.equal(m.kind,'voice');a.equal(m.media,input.media);count++},sendWhatsApp:async()=>{}});
 a.equal(await relay.fromWhatsApp(input),'sent');a.equal(await relay.fromWhatsApp(input),'duplicate');a.equal(count,1);
});
