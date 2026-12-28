'use strict';
const {test}=require('node:test'),a=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {createRouting}=require('./number-routing.cjs');
const owner='15550101010@s.whatsapp.net',other='15550101011@s.whatsapp.net';
const voice={kind:'voice',media:{message:''},replyId:null};
function setup(senders=[owner]){
 let t=1000;
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'bridge-routing-'));
 const routing=createRouting({allowlist:{has:j=>senders.includes(j)},dir,now:()=>t});
 return {routing,advance:ms=>{t+=ms},dir};
}
test('a tagged reply routes and marks that exchange as answered',()=>{
 const {routing}=setup();
 const tag=routing.begin(owner);
 routing.remember(tag,'41');
 a.deepEqual(routing.resolve(null,tag+'\nاطلب حاجة'),{sender:owner,tag,text:'اطلب حاجة'});
 a.equal(routing.resolveUncorrelated().sender,owner);
});
test('a Telegram voice note with no tag continues the exchange whose reply just landed',()=>{
 const {routing}=setup();
 const tag=routing.begin(owner);
 routing.remember(tag,'41');
 routing.resolve(null,tag+'\nتمام');
 a.deepEqual(routing.resolveMessage(voice),{sender:owner,tag,text:''});
});
test('a voice note quoting the request routes to it without needing the window',()=>{
 const {routing}=setup();
 const tag=routing.begin(owner);
 routing.remember(tag,'41');
 a.deepEqual(routing.resolveMessage({...voice,replyId:'41'}),{sender:owner,tag,text:''});
});
test('an untagged voice note with no answered exchange is never delivered',()=>{
 const {routing}=setup();
 const tag=routing.begin(owner);
 routing.remember(tag,'41');
 a.equal(routing.resolveMessage(voice),null);
 a.equal(routing.resolve(null,'رسالة بدون معرّف'),null);
});
test('a newer request closes the window on the older exchange',()=>{
 const {routing}=setup([owner,other]);
 const first=routing.begin(owner);
 routing.remember(first,'41');
 routing.resolve(null,first+'\nتمام');
 routing.begin(other);
 a.equal(routing.resolveMessage(voice),null);
});
test('the attachment window expires',()=>{
 const {routing,advance}=setup();
 const tag=routing.begin(owner);
 routing.remember(tag,'41');
 routing.resolve(null,tag+'\nتمام');
 advance(10*60*1000+1);
 a.equal(routing.resolveMessage(voice),null);
});
test('an untagged text reply never rides the attachment window',()=>{
 const {routing}=setup();
 const tag=routing.begin(owner);
 routing.remember(tag,'41');
 routing.resolve(null,tag+'\nتمام');
 a.equal(routing.resolveMessage({kind:undefined,text:'رد بدون معرّف'}),null);
});
test('a removed number stops receiving voice notes',()=>{
 const {routing}=setup();
 const tag=routing.begin(owner);
 routing.remember(tag,'41');
 routing.resolve(null,tag+'\nتمام');
 const closed=createRouting({allowlist:{has:()=>false},dir:null,now:Date.now});
 a.equal(closed.resolveMessage(voice),null);
 a.equal(routing.resolveUncorrelated().sender,owner);
});
