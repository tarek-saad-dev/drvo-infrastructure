'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto'),http=require('node:http');
const {createMessenger}=require('./messenger.cjs'),{createRouting}=require('./number-routing.cjs');
test('Messenger signed webhook, private pairing, duplicate blocking, restart and reply window',async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-ms-'));const secret='a'.repeat(32),page='123456',psid='789012',token='x'.repeat(40);let time=Date.now(),out=[],inputs=[];
 let m=createMessenger({dir,now:()=>time,fetcher:async(url,options)=>{a.equal(options.headers.Authorization,'Bearer '+token);if(url.endsWith('me?fields=id'))return {ok:true,json:async()=>({id:page})};out.push(JSON.parse(options.body));return {ok:true,json:async()=>({message_id:'sent'})}}});
 const server=http.createServer((req,res)=>m.webhook(req,res,x=>inputs.push(x)));await new Promise(r=>server.listen(0,'127.0.0.1',r));const u='http://127.0.0.1:'+server.address().port;
 const event=(text,mid='unique',sender=psid)=>JSON.stringify({object:'page',entry:[{id:page,messaging:[{sender:{id:sender},recipient:{id:page},timestamp:time,message:{mid,text}}]}]});
 const post=(body,valid=true)=>fetch(u,{method:'POST',headers:{'x-hub-signature-256':valid?'sha256='+crypto.createHmac('sha256',secret).update(body).digest('hex'):'wrong'},body});
 try{
 await m.configure({page,token,secret});let s=m.status();a.equal(s.users.length,0);a.equal((await fetch(u+'?hub.mode=subscribe&hub.challenge=42&hub.verify_token=wrong')).status,403);
 a.equal(await(await fetch(u+'?hub.mode=subscribe&hub.challenge=42&hub.verify_token='+s.verify)).text(),'42');
 a.equal((await post(event('private request','a'),false)).status,403);
 await post(event('private request','a'));a.equal(inputs.length,0);
 const code=m.pair();await post(event(code,'b'));a.deepEqual(m.status().users,['messenger:'+page+':'+psid]);
 await post(event('hello','c'));await post(event('hello','c'));await post(event('intruder','d','789013'));
 a.equal(inputs.length,1);a.equal(inputs[0].sender,'messenger:'+page+':'+psid);
 const shared=JSON.parse(event('', 'share'));shared.entry[0].messaging[0].message.attachments=[{type:'share',payload:{url:'https://www.facebook.com/reel/123'}}];
 await post(JSON.stringify(shared));await post(JSON.stringify(shared));
 a.equal(inputs.length,2);a.equal(inputs[1].text,'https://www.facebook.com/reel/123');
 const audio=JSON.parse(event('', 'audio'));audio.entry[0].messaging[0].message.attachments=[{type:'audio',payload:{url:'https://scontent.xx.fbcdn.net/voice'}}];
 await post(JSON.stringify(audio));a.equal(inputs.length,3);a.equal(inputs[2].kind,'messenger-media');
 const stranger=JSON.parse(event('', 'unknown-audio','789013'));stranger.entry[0].messaging[0].message.attachments=audio.entry[0].messaging[0].message.attachments;await post(JSON.stringify(stranger));a.equal(inputs.length,3);
 const owner='15550101010@s.whatsapp.net',allowlist={has:id=>id===owner||m.allowed(id)};
 let r=createRouting({dir,allowlist});let tag=r.begin(inputs[0].sender);r.remember(tag,101);let wa=r.begin(owner);r.remember(wa,102);
 r=createRouting({dir,allowlist});a.equal(r.resolve(101,'reply').sender,inputs[0].sender);a.equal(r.resolve(102,'reply').sender,owner);a.equal(r.resolve(101,wa+' conflict'),null);
 await m.send(inputs[0].sender,'reply');a.equal(out.at(-1).recipient.id,psid);a.equal(out.at(-1).message.text,'reply');
 a.equal(fs.statSync(path.join(dir,'messenger-private.json')).mode&0o777,0o600);
 time+=24*3600000;await a.rejects(m.send(inputs[0].sender,'late'));
 m.remove(inputs[0].sender);a.equal(r.resolve(101,'reply'),null);
 }finally{server.close();fs.rmSync(dir,{recursive:true})}
});
test('a dead page token is reported and a new one replaces it without unpairing',async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-ms-rotate-'));const page='123456',other='654321',psid='789012',secret='b'.repeat(32),token='x'.repeat(40),time=Date.now();
 try{
  fs.writeFileSync(path.join(dir,'messenger-private.json'),JSON.stringify({config:{page,token,secret,verify:'v'.repeat(48)},users:{['messenger:'+page+':'+psid]:time},seen:['m1'],pair:null}),{mode:0o600});
  let dead=true;
  const m=createMessenger({dir,now:()=>time,fetcher:async()=>dead?{ok:false,status:401,json:async()=>({error:{code:190,error_subcode:467,type:'OAuthException'}})}:{ok:true,json:async()=>({id:page})}});
  a.deepEqual(await m.check(),{configured:true,at:time,ok:false,status:401,code:190,subcode:467});
  a.equal(m.status().health.ok,false);
  dead=false;
  a.equal((await m.check()).ok,true);
  await m.rotate({page,token:'y'.repeat(40),secret});
  const after=m.status();
  a.equal(after.health.ok,null);
  a.deepEqual(after.users,['messenger:'+page+':'+psid]);
  a.equal(after.verify,'v'.repeat(48));
  await a.rejects(()=>m.rotate({page:other,token:'z'.repeat(40),secret}),/messenger-page-mismatch/);
  await a.rejects(()=>m.rotate({page,token:'short',secret}),/messenger-config-invalid/);
  a.equal(fs.statSync(path.join(dir,'messenger-private.json')).mode&0o777,0o600);
 }finally{fs.rmSync(dir,{recursive:true})}
});
