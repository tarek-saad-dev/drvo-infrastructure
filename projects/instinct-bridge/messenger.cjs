'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {collectMessenger}=require('./messenger-intake.cjs');
const digits=x=>typeof x==='string'&&/^\d{5,30}$/.test(x);
const identity=(page,psid)=>'messenger:'+page+':'+psid;
const isIdentity=x=>typeof x==='string'&&/^messenger:\d{5,30}:\d{5,30}$/.test(x);
const rand=()=>crypto.randomBytes(24).toString('hex');
const equal=(a,b)=>typeof a==='string'&&typeof b==='string'&&Buffer.byteLength(a)===Buffer.byteLength(b)&&crypto.timingSafeEqual(Buffer.from(a),Buffer.from(b));
const HOUR=3600000;
function createMessenger({dir,now=Date.now,fetcher=fetch,onError=()=>{}}){
 const file=path.join(dir,'messenger-private.json');
 let state={config:null,users:{},pair:null,seen:[]};
 let health={at:null,ok:null,status:null,code:null,subcode:null};
 if(fs.existsSync(file))state=JSON.parse(fs.readFileSync(file,'utf8'));
 function save(next){const temp=file+'.tmp';fs.writeFileSync(temp,JSON.stringify(next),{mode:0o600});fs.renameSync(temp,file);state=next}
 function allowed(id){return !!state.config&&isIdentity(id)&&id.split(':')[1]===state.config.page&&Object.hasOwn(state.users,id)}
 async function graph(url,token,opts={}){
  const response=await fetcher('https://graph.facebook.com/v25.0/'+url,{...opts,headers:{'Authorization':'Bearer '+token,...opts.headers},redirect:'error',signal:AbortSignal.timeout(15000)});
  if(!response.ok){
   const e=Error('messenger-api-error');e.status=response.status;
   try{const body=await response.json();e.code=body?.error?.code??null;e.subcode=body?.error?.error_subcode??null}catch{}
   throw e;
  }
  return response.json();
 }
 const validCredentials=({page,token,secret})=>digits(page)&&typeof token==='string'&&/^[A-Za-z0-9._-]{20,2048}$/.test(token)&&typeof secret==='string'&&/^[a-f0-9]{32}$/i.test(secret);
 async function configure({page,token,secret}){
  if(!validCredentials({page,token,secret}))throw Error('messenger-config-invalid');
  const me=await graph('me?fields=id',token);
  if(String(me.id)!==page)throw Error('messenger-page-mismatch');
  const verify=rand();
  save({config:{page,token,secret,verify},users:{},seen:[],pair:null});
  health={at:null,ok:null,status:null,code:null,subcode:null};
 }
 // Replace a dead or rotated token without losing the webhook verify token or paired users.
 async function rotate({page,token,secret}){
  if(!state.config)throw Error('messenger-not-configured');
  if(!validCredentials({page,token,secret}))throw Error('messenger-config-invalid');
  const me=await graph('me?fields=id',token);
  if(String(me.id)!==page)throw Error('messenger-page-mismatch');
  const samePage=String(page)===String(state.config.page);
  save({...state,config:{page:String(page),token,secret,verify:state.config.verify||rand()},users:samePage?state.users:{},seen:samePage?state.seen:[],pair:null});
  health={at:null,ok:null,status:null,code:null,subcode:null};
 }
 // Read-only credential probe for the admin panel and the periodic heartbeat.
 async function check(){
  if(!state.config)return {configured:false,ok:null,at:null,status:null,code:null,subcode:null};
  const config=state.config;
  try{
   const me=await graph(config.page+'?fields=id',config.token);
   health={at:now(),ok:String(me?.id)===String(config.page),status:200,code:null,subcode:null};
  }catch(e){
   health={at:now(),ok:false,status:e?.status??null,code:e?.code??null,subcode:e?.subcode??null};
  }
  return {configured:true,...health};
 }
 function pair(){if(!state.config)throw Error('messenger-not-configured');const code='DRVO CONNECT '+rand();save({...state,pair:{code,expires:now()+10*60000}});return code}
 function status(){return {configured:!!state.config,page:state.config?.page,verify:state.config?.verify,users:Object.keys(state.users),pair:state.pair?.expires>now()?state.pair.code:null,health}}
 function remove(id){if(!allowed(id))return;const users={...state.users};delete users[id];save({...state,users})}
 async function send(id,text){
  if(!allowed(id)||now()-state.users[id]>=24*HOUR)throw Error('messenger-window-or-permission');
  const psid=id.split(':')[2];
  const config=state.config;
  // Meta text payload cap; split safely at Unicode code points.
  const chars=Array.from(text);for(let i=0;i<chars.length;i+=1800){
   if(!allowed(id)||state.config!==config||now()-state.users[id]>=24*HOUR)throw Error('messenger-window-or-permission');
   await graph(config.page+'/messages',config.token,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({recipient:{id:psid},messaging_type:'RESPONSE',message:{text:chars.slice(i,i+1800).join('')}})});
  }
 }
 async function webhook(req,res,enqueue){
  const config=state.config;if(!config){res.writeHead(404);res.end();return}
  if(req.method==='GET'){
   const u=new URL(req.url,'http://localhost');
   const challenge=u.searchParams.get('hub.challenge');
   if(u.searchParams.get('hub.mode')==='subscribe'&&equal(u.searchParams.get('hub.verify_token'),config.verify)&&/^\d{1,40}$/.test(challenge||'')){res.writeHead(200,{'Content-Type':'text/plain'});res.end(challenge);return}
   res.writeHead(403);res.end();return;
  }
  if(req.method!=='POST'){res.writeHead(405);res.end();return}
  let size=0,chunks=[];for await(const c of req){size+=c.length;if(size>65536){res.writeHead(413);res.end();return}chunks.push(c)}
  const raw=Buffer.concat(chunks);
  const sig='sha256='+crypto.createHmac('sha256',config.secret).update(raw).digest('hex');
  if(!equal(req.headers['x-hub-signature-256'],sig)||state.config!==config){res.writeHead(403);res.end();return}
  let body;try{body=JSON.parse(raw)}catch{res.writeHead(400);res.end();return}
  if(body.object!=='page'||!Array.isArray(body.entry)){res.writeHead(400);res.end();return}
  const pending=[];
  for(const entry of body.entry){
   if(String(entry.id)!==config.page||!Array.isArray(entry.messaging))continue;
   for(const e of entry.messaging){
    if(!digits(e.sender?.id)||String(e.recipient?.id)!==config.page||e.message?.is_echo||typeof e.message?.mid!=='string'||e.message.mid.length>512||!Number.isFinite(e.timestamp)||e.timestamp>now()+60000||e.timestamp<now()-24*HOUR)continue;
    const mid=e.message.mid,id=identity(config.page,e.sender.id);
    if(state.seen.includes(mid))continue;
    const pairing=state.pair;
    if(pairing&&pairing.expires>now()&&equal(e.message.text,pairing.code)&&Object.keys(state.users).length<20){
     save({...state,pair:null,users:{...state.users,[id]:e.timestamp},seen:[...state.seen,mid].slice(-1024)});
     pending.push(()=>send(id,'تم ربط Messenger بـ DRVO Connect.').catch(()=>onError('messenger-pair-reply-failed')));continue;
    }
    if(!allowed(id))continue;
    save({...state,users:{...state.users,[id]:Math.max(state.users[id],e.timestamp)},seen:[...state.seen,mid].slice(-1024)});
    const {items,unsupported}=collectMessenger(e.message);
    for(let i=0;i<items.length;i++)pending.push(()=>enqueue({id:'messenger:'+mid+':'+i,sender:id,...items[i]}));
    if(unsupported)pending.push(()=>send(id,'بعض المرفقات لم تُرسل: ابعت الرابط المباشر أو ملف صورة/فيديو/صوت/مستند من Messenger. الحد 4 مرفقات و32 ميجابايت لكل ملف.').catch(()=>onError('messenger-attachment-notice-failed')));
   }
  }
  res.writeHead(200);res.end('EVENT_RECEIVED');for(const fn of pending)Promise.resolve().then(fn).catch(()=>onError('messenger-enqueue-failed'));
 }
 return {configure,rotate,check,pair,status,remove,allowed,send,webhook};
}
module.exports={createMessenger,isIdentity};
