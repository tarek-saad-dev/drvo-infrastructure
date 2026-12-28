'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {createAdmin,createAllowlist,hash}=require('./admin.cjs');
const {incoming,createRouting}=require('./number-routing.cjs');
const owner='15550101010@s.whatsapp.net',bot='15550101011@s.whatsapp.net',other='15550101012@s.whatsapp.net',third='15550101013@s.whatsapp.net';
function temp(){return fs.mkdtempSync(path.join(os.tmpdir(),'drvo-admin-'))}
test('persist allowlist, protect primary and exclude bot',()=>{const dir=temp();try{let l=createAllowlist({dir,owner,bot});l.add(other.split('@')[0]);a.equal(l.has(other),true);l=createAllowlist({dir,owner,bot});a.equal(l.has(other),true);a.throws(()=>l.remove(owner.split('@')[0]));a.throws(()=>l.add(bot.split('@')[0]));l.remove(other.split('@')[0]);a.equal(l.has(other),false)}finally{fs.rmSync(dir,{recursive:true})}});
test('private sender filtering and reliable reply routing',()=>{const dir=temp();try{const l=createAllowlist({dir,owner,bot});l.add(other.split('@')[0]);l.add(third.split('@')[0]);const r=createRouting({owner,allowlist:l});
 const msg=(remoteJid,remoteJidAlt)=>({key:{id:'1',remoteJid,remoteJidAlt},messageTimestamp:100,message:{conversation:'hello'}});
 a.equal(incoming(msg(other),l).sender,other);a.equal(incoming(msg('9@lid',other),l).sender,other);a.equal(incoming(msg('9@g.us',other),l),null);
 const x=r.begin(other),y=r.begin(third);r.remember(x,1);r.remember(y,2);a.equal(r.resolve(1).sender,other);a.equal(r.resolve(2).sender,third);a.equal(r.resolve(null),null);a.equal(r.resolve(99),null);l.remove(other.split('@')[0]);a.equal(r.resolve(1),null)
 }finally{fs.rmSync(dir,{recursive:true})}});
test('admin requires secret and CSRF and scopes session cookie',async()=>{const dir=temp();const l=createAllowlist({dir,owner,bot});const token='a'.repeat(64);const s=createAdmin({allowlist:l,owner,tokenHash:hash(token),status:()=>true});await new Promise(r=>s.listen(0,'127.0.0.1',r));const url='http://127.0.0.1:'+s.address().port;const post=(p,data,cookie)=>fetch(url+p,{method:'POST',redirect:'manual',headers:{'Content-Type':'application/x-www-form-urlencoded',...(cookie?{cookie}:{})},body:new URLSearchParams(data)});
 try{a.equal((await post('/add',{number:other.split('@')[0]})).status,403);a.equal((await post('/login',{token:'wrong'})).status,403);const r=await post('/login',{token});a.equal(r.status,303);a.match(r.headers.get('set-cookie'),/HttpOnly; Secure; SameSite=Strict/);const cookie=r.headers.get('set-cookie').split(';')[0];const body=await(await fetch(url+'/?tracking=1',{headers:{cookie}})).text();const csrf=body.match(/name="csrf" value="([a-f0-9]+)"/)[1];a.equal((await post('/add',{number:other.split('@')[0],csrf:'invalid'},cookie)).status,403);a.equal((await post('/add',{number:other.split('@')[0],csrf},cookie)).status,303);a.equal(l.has(other),true);a.equal((await post('/remove',{number:other.split('@')[0],csrf},cookie)).status,303);a.equal(l.has(other),false)}finally{s.close();fs.rmSync(dir,{recursive:true})}});
test('delayed out-of-order replies remain correlated across restart; ambiguous replies are never forwarded',()=>{
 const dir=temp();try{
 const l=createAllowlist({dir,owner,bot});l.add(other.split('@')[0]);let time=1000;
 let r=createRouting({allowlist:l,dir,now:()=>time,ttl:86400000});
 const x=r.begin(other);r.remember(x,101);const y=r.begin(owner);r.remember(y,102);
 time+=3600000;r=createRouting({allowlist:l,dir,now:()=>time,ttl:86400000});
 a.deepEqual(r.resolve(null,x+'\nlate answer'),{sender:other,tag:x,text:'late answer'});
 a.equal(r.resolve(102,'owner answer').sender,owner);
 a.equal(r.resolve(101,y+' wrong'),null);
 a.equal(r.resolve(null,x+' '+y),null);
 a.equal(r.resolve(null,'quoted '+x),null);
 a.equal(r.resolve(null,'unmatched'),null);
 a.equal(r.resolve(999,'unmatched'),null);
 a.equal(r.resolve(null,'[DRVO:'+'f'.repeat(32)+'] unknown'),null);
 r.remember(x,103);a.equal(r.resolve(103,'follow up').sender,other);
 l.remove(other.split('@')[0]);a.equal(r.resolve(101),null);
 time+=86400000;a.equal(r.resolve(102),null);
 a.equal(fs.statSync(path.join(dir,'routing-index.json')).mode&0o777,0o600);
 }finally{fs.rmSync(dir,{recursive:true})}
});
test('the admin page shows a dead Messenger credential and accepts a replacement token',async()=>{
 const dir=temp();const l=createAllowlist({dir,owner,bot});const token='a'.repeat(64);const rotated=[];
 const state={configured:true,page:'123456',verify:'v'.repeat(48),users:['messenger:123456:789012'],pair:null,health:{at:Date.now(),ok:false,status:401,code:190,subcode:467}};
 const messenger={status:()=>state,pair:()=>{},remove:()=>{},configure:async()=>{throw Error('already-configured')},rotate:async c=>{rotated.push(c)},send:async()=>{},allowed:()=>true,webhook:async()=>{}};
 const s=createAdmin({allowlist:l,owner,tokenHash:hash(token),status:()=>true,messenger});
 await new Promise(r=>s.listen(0,'127.0.0.1',r));const url='http://127.0.0.1:'+s.address().port;
 const post=(p,data,cookie)=>fetch(url+p,{method:'POST',redirect:'manual',headers:{'Content-Type':'application/x-www-form-urlencoded',...(cookie?{cookie}:{})},body:new URLSearchParams(data)});
 try{
  const r=await post('/login',{token});const cookie=r.headers.get('set-cookie').split(';')[0];
  const body=await(await fetch(url+'/',{headers:{cookie}})).text();
  a.match(body,/بيانات الربط لا تعمل/);a.match(body,/كود 190\/467/);a.match(body,/messenger-rotate/);
  const csrf=body.match(/name="csrf" value="([a-f0-9]+)"/)[1];
  a.equal((await post('/messenger-rotate',{page:'123456',token:'n'.repeat(40),secret:'c'.repeat(32),csrf},cookie)).status,303);
  a.equal(rotated.length,1);a.equal(rotated[0].token,'n'.repeat(40));
  a.equal((await post('/messenger-rotate',{page:'123456',token:'n'.repeat(40),secret:'c'.repeat(32),csrf:'bad'},cookie)).status,403);
  a.equal(rotated.length,1);
 }finally{s.close();fs.rmSync(dir,{recursive:true})}
});
