'use strict';
const {test}=require('node:test');
const a=require('node:assert/strict');
const {phoneJid,pn,waText,tgText,createRelay}=require('./relay.cjs');
const owner=phoneJid('15550101010');
const wa=(over={})=>({key:{id:'m1',remoteJid:owner,fromMe:false,...over},messageTimestamp:100,message:{conversation:'hello'}});
const tg=(over={})=>({isPrivate:true,message:{id:1,senderId:'99',chatId:'99',date:100,message:'reply',...over}});
test('allow only designated WhatsApp user',()=>{
 a.deepEqual(waText(wa(),owner,99),{id:'m1',text:'hello'});
 for(const remoteJid of ['15550101011@s.whatsapp.net','123@g.us','status@broadcast','123@lid']) a.equal(waText(wa({remoteJid}),owner),null);
 a.equal(waText(wa({fromMe:true}),owner),null);
});
test('linked identifiers require matching server supplied phone alias',()=>{
 a.equal(waText(wa({remoteJid:'123@lid',remoteJidAlt:owner}),owner).text,'hello');
 a.equal(waText(wa({remoteJid:'123@g.us',remoteJidAlt:owner}),owner),null);
 a.equal(pn('15550101010:4@s.whatsapp.net'),owner);
});
test('ignore old and non-text messages',()=>{
 a.equal(waText(wa(),owner,101),null);
 a.equal(waText({...wa(),message:{imageMessage:{}}},owner),null);
 a.equal(tgText(tg(),99,101),null);
});
test('only private messages from the exact Instinct peer',()=>{
 a.deepEqual(tgText(tg(),99),{id:'1',text:'reply'});
 a.equal(tgText(tg({senderId:'100'}),99),null);
 a.equal(tgText(tg({chatId:'100'}),99),null);
 a.equal(tgText(tg({out:true}),99),null);
 a.equal(tgText({...tg(),isPrivate:false},99),null);
});
test('serialized, bidirectional, no duplicate delivery',async()=>{
 const got=[]; const r=createRelay({sendTelegram:async t=>{got.push('tg:'+t)},sendWhatsApp:async t=>{got.push('wa:'+t)}});
 const m={id:'1',text:'hello'};
 a.deepEqual(await Promise.all([r.fromWhatsApp(m),r.fromWhatsApp(m),r.fromTelegram({id:'1',text:'reply'})]),['sent','duplicate','sent']);
 a.deepEqual(got,['tg:hello','wa:reply']);
});
test('uncertain send never retries automatically',async()=>{
 let n=0;const r=createRelay({sendTelegram:async()=>{n++;throw Error()},sendWhatsApp:async()=>{}});
 const m={id:'1',text:'hello'};a.equal(await r.fromWhatsApp(m),'uncertain');a.equal(await r.fromWhatsApp(m),'duplicate');a.equal(n,1);
});
test('bounded queue rejects overflow',async()=>{
 let finish;const gate=new Promise(r=>finish=r);const r=createRelay({maxPending:1,sendTelegram:()=>gate,sendWhatsApp:async()=>{}});
 const p=r.fromWhatsApp({id:'1',text:'hello'});a.equal(await r.fromWhatsApp({id:'2',text:'world'}),'full');finish();a.equal(await p,'sent');
});
