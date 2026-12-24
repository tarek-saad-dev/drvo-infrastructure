'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {EventEmitter}=require('node:events');
const {store}=require('./app.cjs'),{createRegistry}=require('./relay.cjs'),{attachAuthorizedBridge}=require('./authorized-bridge.cjs');
const date=()=>Math.floor(Date.now()/1000)+1;
function mock({tg='10',wa='201000000001',peer='30',authorized=true,bot=true}={}){
 const tgMessages=[],waMessages=[],handlers=new Set();let disconnected=false,ended=false;
 const telegram={checkAuthorization:async()=>authorized,getMe:async()=>({id:tg,bot:false}),getEntity:async()=>({id:peer,bot}),
  addEventHandler:h=>handlers.add(h),removeEventHandler:h=>handlers.delete(h),sendMessage:async(_p,o)=>{tgMessages.push(o.message);return{id:99}},disconnect:async()=>{disconnected=true}};
 const whatsapp={user:{id:wa+'@s.whatsapp.net'},ev:new EventEmitter(),sendMessage:async(target,content)=>{waMessages.push({target,content})},end:()=>{ended=true}};
 return {telegram,whatsapp,newMessageEvent:{},tgMessages,waMessages,handlers,get closed(){return disconnected&&ended}};
}
async function fixture(t){
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-authorized-test-'));const db=store(path.join(root,'db'));
 t.after(()=>{db.close();fs.rmSync(root,{recursive:true,force:true})});
 const a=await db.register({invite:db.invite(),login:'alice',label:'A',password:'test-only-password-47'}),b=await db.register({invite:db.invite(),login:'bobby',label:'B',password:'test-only-password-47'});
 db.numbers(a,'201000000001','201000000002');db.numbers(b,'201000000003','201000000004');db.consentPilot(a);db.consentPilot(b);
 return {db,root,a,b,registry:createRegistry({db,dir:path.join(root,'routing')})}
}
test('requires authorization and verifies actual identities before any subscription',async t=>{
 const {db,a,registry}=await fixture(t),m=mock();
 const args={db,registry,tenantId:a,...m};
 await assert.rejects(attachAuthorizedBridge(args),/provider-authorization-required/);assert.equal(m.handlers.size,0);
 const wrong=mock({wa:'201000000003'});
 await assert.rejects(attachAuthorizedBridge({...args,...wrong,approvedUse:true}),/wrong-whatsapp-account/);assert.equal(wrong.handlers.size,0);
 const noAuth=mock({authorized:false});await assert.rejects(attachAuthorizedBridge({...args,...noAuth,approvedUse:true}),/telegram-not-authorized/);
});
test('authenticated adapter routes only allowed messages, no history, unsubscribes on close',async t=>{
 const {db,a,registry}=await fixture(t),m=mock();
 const bridge=await attachAuthorizedBridge({db,registry,tenantId:a,...m,approvedUse:true});
 function event(phone,id='w1',type='notify'){m.whatsapp.ev.emit('messages.upsert',{type,messages:[{key:{id,remoteJid:phone+'@s.whatsapp.net',fromMe:false},messageTimestamp:date(),message:{conversation:'hello'}}]})}
 event('201000000004');event('201000000002','history','append');event('201000000002');
 await new Promise(r=>setImmediate(r));assert.equal(m.tgMessages.length,1);
 for(const h of m.handlers)h({isPrivate:true,message:{id:101,date:date(),senderId:'30',chatId:'30',replyTo:{replyToMsgId:99},message:'hello back'}});
 await new Promise(r=>setImmediate(r));assert.deepEqual(m.waMessages,[{target:'201000000002@s.whatsapp.net',content:{text:'hello back'}}]);
 await bridge.close();assert.equal(m.handlers.size,0);assert.equal(m.whatsapp.ev.listenerCount('messages.upsert'),0);assert.equal(m.closed,true);
 event('201000000002','after');assert.equal(m.tgMessages.length,1);
});
test('verified identity is reserved across runtime restarts, and paired number cannot be silently changed',async t=>{
 const {db,root,a,b,registry}=await fixture(t),m=mock();
 const bridge=await attachAuthorizedBridge({db,registry,tenantId:a,...m,approvedUse:true});await bridge.close();
 const fresh=createRegistry({db,dir:path.join(root,'routing')});
 const duplicate=mock({tg:'10',wa:'201000000003'});
 await assert.rejects(attachAuthorizedBridge({db,registry:fresh,tenantId:b,...duplicate,approvedUse:true}));
 assert.equal(duplicate.handlers.size,0);
 assert.throws(()=>db.numbers(a,'201000000006','201000000002'),/binding-change-requires-unlink/);
 db.numbers(a,'201000000001','201000000007');assert.equal(db.view(a).owner,'201000000007');
});
test('revoked provider authorization stops both directions even before worker shutdown',async t=>{
 const {db,a,registry}=await fixture(t),m=mock();let approved=true;
 const bridge=await attachAuthorizedBridge({db,registry,tenantId:a,...m,approvedUse:true,providerAuthorized:()=>approved});
 m.whatsapp.ev.emit('messages.upsert',{type:'notify',messages:[{key:{id:'before',remoteJid:'201000000002@s.whatsapp.net',fromMe:false},messageTimestamp:date(),message:{conversation:'before'}}]});
 await new Promise(r=>setImmediate(r));assert.equal(m.tgMessages.length,1);
 approved=false;
 m.whatsapp.ev.emit('messages.upsert',{type:'notify',messages:[{key:{id:'after',remoteJid:'201000000002@s.whatsapp.net',fromMe:false},messageTimestamp:date(),message:{conversation:'after'}}]});
 for(const h of m.handlers)h({isPrivate:true,message:{id:101,date:date(),senderId:'30',chatId:'30',replyTo:{replyToMsgId:99},message:'late'}});
 await new Promise(r=>setImmediate(r));assert.equal(m.tgMessages.length,1);assert.deepEqual(m.waMessages,[]);await bridge.close();
});
