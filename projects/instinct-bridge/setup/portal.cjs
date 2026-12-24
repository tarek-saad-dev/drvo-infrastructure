'use strict';
const http=require('node:http'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {createRequire}=require('node:module');
const {pathToFileURL}=require('node:url');
const hash=s=>crypto.createHash('sha256').update(s).digest('hex');
const random=()=>crypto.randomBytes(32).toString('hex');
// Never write remote exception strings, stack traces, or account input to logs.
const knownErrors=new Set(['API_ID_INVALID','API_ID_PUBLISHED_FLOOD','PHONE_NUMBER_INVALID','PHONE_NUMBER_BANNED','PHONE_NUMBER_FLOOD','PHONE_CODE_INVALID','PHONE_CODE_EXPIRED','SESSION_PASSWORD_NEEDED','PASSWORD_HASH_INVALID','FLOOD_WAIT','ETIMEDOUT','ECONNREFUSED','ECONNRESET','ENETUNREACH','EACCES','ERR_PACKAGE_PATH_NOT_EXPORTED','MODULE_NOT_FOUND','ERR_MODULE_NOT_FOUND']);
function errorCode(e){for(const v of [e?.errorMessage,e?.code]){if(knownErrors.has(v))return v;if(typeof v==='string'&&/^FLOOD_WAIT_[0-9]+$/.test(v))return 'FLOOD_WAIT'}return e instanceof TypeError?'TYPE_ERROR':'UNKNOWN'}
function failure(phase,e){const safePhase=['SDK','TELEGRAM_INIT','TELEGRAM_CONNECT','TELEGRAM_AUTH','TELEGRAM_PEER','SESSION_SAVE','WHATSAPP','CONFIG_SAVE'].includes(phase)?phase:'UNKNOWN';return safePhase+'_'+errorCode(e)}
async function loadSDK(release){
 const req=createRequire(path.join(release,'package.json'));
 const {TelegramClient}=req('teleproto'),{StringSession}=req('teleproto/sessions');
 const {pn,phoneJid}=req('./relay.cjs');
 // Resolve ESM using its import export, never the CommonJS-only export map.
 const dir=path.join(release,'node_modules','@whiskeysockets','baileys');
 const meta=JSON.parse(fs.readFileSync(path.join(dir,'package.json'),'utf8'));
 let entry=meta.exports?.['.']??meta.exports??meta.main;
 while(entry&&typeof entry==='object')entry=entry.import??entry.node??entry.default??entry.require;
 if(typeof entry!=='string')entry=meta.main;
 if(typeof entry!=='string')throw Error('missing-wa-entry');
 const target=path.resolve(dir,entry);
 if(!target.startsWith(dir+path.sep))throw Error('invalid-wa-entry');
 const w=await import(pathToFileURL(target).href);
 const pino=req('pino');
 if(typeof TelegramClient!=='function'||typeof StringSession!=='function'||typeof w.default!=='function'||typeof w.useMultiFileAuthState!=='function')throw Error('invalid-sdk');
 return {TelegramClient,StringSession,pn,phoneJid,w,pino};
}
const safe=(a,b)=>typeof a==='string'&&typeof b==='string'&&a.length===b.length&&crypto.timingSafeEqual(Buffer.from(a),Buffer.from(b));
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const validPhone=s=>/^[1-9][0-9]{7,14}$/.test(s||'');
const validConfig=f=> validPhone(f.owner)&&validPhone(f.bot)&&f.owner!==f.bot&&validPhone(f.telegram)&&/^[1-9][0-9]{0,9}$/.test(f.apiId||'')&&Number(f.apiId)<=2147483647&&/^[0-9a-f]{32}$/i.test(f.apiHash||'');
function createPortal({tokenHash,begin,now=Date.now,ttl=25*60*1000,basePath='/'}){
 if(!/^[a-f0-9]{64}$/.test(tokenHash))throw Error('Invalid token hash');
 if(!/^\/(?:[a-z0-9_-]+\/)*$/.test(basePath))throw Error('Invalid base path');
 const until=now()+ttl; let session=null,used=false,failures=0,stage='config',pairing='',decision=null,closed=false,diagnostic='UNKNOWN_UNKNOWN';
 const nonce=random(), csrf=random();
 function page(body,refresh=false){return '<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DRVO | ربط Instinct</title>'+(refresh?'<meta http-equiv="refresh" content="3">':'')+'<style nonce="'+nonce+'">body{font:17px system-ui;background:#f4f6f8;color:#17232d;margin:0;padding:22px}main{max-width:490px;margin:30px auto;background:white;padding:22px;border-radius:18px}h1{font-size:26px}p{line-height:1.8}label{display:block;margin:12px 0}input{width:100%;box-sizing:border-box;padding:12px;border:1px solid #b6c3c7;border-radius:10px;font-size:17px;direction:ltr}button{background:#176646;color:white;border:0;padding:14px;width:100%;border-radius:10px;font-size:17px;margin-top:14px}code{font-size:26px;display:block;text-align:center;direction:ltr;letter-spacing:2px}small{color:#53616a}</style><main><h1>ربط Instinct</h1>'+body+'</main></html>'}
 function form(inner,action='step'){return '<form method="post" action="'+basePath+action+'"><input type="hidden" name="csrf" value="'+csrf+'">'+inner+'</form>'}
 function field(name,label,type='text'){return '<label>'+label+'<input name="'+name+'" type="'+type+'" autocomplete="off" required></label>'}
 function html(res,status,body,refresh=false){res.writeHead(status,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'none'; style-src 'nonce-"+nonce+"'; script-src 'nonce-"+nonce+"'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"});res.end(page(body,refresh))}
 function redirect(res,cookie){res.writeHead(303,{Location:basePath, 'Cache-Control':'no-store',...(cookie?{'Set-Cookie':cookie}:{})});res.end()}
 function render(res){
   if(stage==='config')return html(res,200,'<p>استخدم بيانات حساباتك فقط. البيانات تذهب إلى خدمة DRVO على سيرفرك، ولا تظهر على GitHub.</p><p>بيانات تطبيق تيليجرام موجودة في <a href="https://my.telegram.org/apps" rel="noreferrer" target="_blank">my.telegram.org/apps</a>.</p>'+form(field('owner','رقم واتساب الشخصي (دولي بدون +)')+field('bot','رقم واتساب البوت (دولي بدون +)')+field('telegram','رقم حساب تيليجرام المرتبط بـ Instinct (دولي بدون +)')+field('apiId','Telegram API ID')+field('apiHash','Telegram API Hash','password')+'<button>ابدأ الربط</button>','config'));
   if(stage==='telegram-code'||stage==='telegram-password')return html(res,200,'<p>'+ (stage==='telegram-code'?'افتح تطبيق تيليجرام وادخل كود تسجيل الدخول الذي وصلك.':'ادخل كلمة مرور التحقق بخطوتين في تيليجرام.')+'</p>'+form(field('value',stage==='telegram-code'?'كود تيليجرام':'كلمة المرور','password')+'<button>تأكيد</button>'));
   if(stage==='whatsapp-pair')return html(res,200,'<p>افتح حساب واتساب المخصص للبوت ثم الأجهزة المرتبطة ← ربط جهاز ← الربط برقم الهاتف. أدخل هذا الكود:</p><code>'+esc(pairing)+'</code><p>الصفحة تتابع الربط تلقائيًا.</p>',true);
   if(stage==='complete')return html(res,200,'<p>✅ تم تسجيل الدخول للحسابين. ارجع للمحادثة وأخبرني أن الربط تم، لتفعيل الخدمة.</p>'+form('<button>إغلاق صفحة الربط</button>','finish'));
   if(stage==='error')return html(res,500,'<p>تعذر إكمال الربط. ارجع للمحادثة لإعادة المحاولة الآمنة. لم تُنشر بياناتك.</p><p>رمز التشخيص: <code>'+esc(diagnostic)+'</code></p>');
   return html(res,200,'<p>جاري الاتصال، انتظر لحظات...</p>',true);
 }
 const controller={waitFor(next){stage=next;return new Promise((resolve,reject)=>{decision={resolve,reject};});},pair(code){pairing=String(code);stage='whatsapp-pair'},processing(){stage='processing'},complete(){pairing='';stage='complete'},fail(code){pairing='';diagnostic=typeof code==='string'&&/^[A-Z_]{1,80}$/.test(code)?code:'UNKNOWN_UNKNOWN';stage='error'}};
 async function body(req){let len=0,chunks=[];for await(const chunk of req){len+=chunk.length;if(len>8192)throw Error('too-large');chunks.push(chunk)}return Object.fromEntries(new URLSearchParams(Buffer.concat(chunks).toString('utf8')))}
 async function handler(req,res){
  try{
   if(closed||now()>=until)return html(res,410,'<p>انتهت صلاحية الرابط.</p>');
   const authed=session&&safe((req.headers.cookie||'').split(';').map(x=>x.trim()).find(x=>x.startsWith('drvo_setup='))?.slice(11),session);
   if(req.method==='GET'&&req.url==='/'){
     if(authed)return render(res);
     if(used)return html(res,403,'<p>الرابط استُخدم بالفعل.</p>');
     return html(res,200,'<p>رابط خاص صالح لمرة واحدة.</p><form method="post" action="'+basePath+'login" id="login"><label>رمز الربط<input name="token" id="token" type="password" required></label><button>متابعة</button></form><script nonce="'+nonce+'">const t=location.hash.slice(1);if(/^[a-f0-9]{64}$/.test(t)){history.replaceState(null,"",location.pathname);document.getElementById("token").value=t;document.getElementById("login").submit()}</script>');
   }
   if(req.method!=='POST'||!['/login','/config','/step','/finish'].includes(req.url))return html(res,404,'<p>غير متاح.</p>');
   if(!(req.headers['content-type']||'').startsWith('application/x-www-form-urlencoded'))return html(res,415,'<p>طلب غير صالح.</p>');
   if(req.url!=='/login'&&!authed)return html(res,403,'<p>غير مصرح.</p>');
   const f=await body(req);
   if(req.url==='/login'){
     if(used||failures>=8||!safe(hash(f.token||''),tokenHash)){failures++;return html(res,403,'<p>الرابط غير صالح. ارجع للمحادثة.</p>')}
     used=true;session=random();return redirect(res,'drvo_setup='+session+'; Path='+basePath+'; HttpOnly; Secure; SameSite=Strict; Max-Age=1500');
   }
   if(!safe(f.csrf,csrf))return html(res,403,'<p>طلب غير صالح.</p>');
   if(req.url==='/config'&&stage==='config'){
     if(!validConfig(f))return html(res,400,'<p>تأكد من الأرقام الدولية المختلفة وبيانات Telegram API. <a href="'+basePath+'">حاول تاني</a></p>');
     stage='processing';Promise.resolve().then(()=>begin(f,controller)).catch(()=>controller.fail('UNKNOWN_UNKNOWN'));return redirect(res);
   }
   if(req.url==='/step'&&decision&&['telegram-code','telegram-password'].includes(stage)&&f.value&&f.value.length<=256){const d=decision;decision=null;stage='processing';d.resolve(f.value);return redirect(res)}
   if(req.url==='/finish'&&stage==='complete'){closed=true;html(res,200,'<p>تم إغلاق الرابط.</p>');setTimeout(()=>server.close(),200);return}
   return html(res,409,'<p>الخطوة غير متاحة. <a href="'+basePath+'">ارجع</a></p>');
  }catch{return html(res,400,'<p>تعذر معالجة الطلب.</p>')}
 }
 const server=http.createServer(handler);server.requestTimeout=10000;server.headersTimeout=10000;
 return {server,controller};
}
async function connectAccounts(f,c,{release,state}){
 let phase='SDK',telegram;
 try{
 const {TelegramClient,StringSession,pn,phoneJid,w,pino}=await loadSDK(release);
 phase='TELEGRAM_INIT';
 telegram=new TelegramClient(new StringSession(''),Number(f.apiId),f.apiHash,{connectionRetries:3});telegram.setLogLevel('none');
 phase='TELEGRAM_CONNECT';
 await telegram.connect();
 phase='TELEGRAM_AUTH';
 await telegram.start({phoneNumber:async()=> '+'+f.telegram,phoneCode:()=>c.waitFor('telegram-code'),password:()=>c.waitFor('telegram-password'),onError:e=>{throw e}});
 phase='TELEGRAM_PEER';
 const peer=await telegram.getEntity('instinct_telegram_bot');if(!peer?.bot||!peer.id)throw Error('wrong-peer');
 phase='SESSION_SAVE';
 fs.writeFileSync(path.join(state,'telegram.session'),telegram.session.save(),{mode:0o600,flag:'wx'});
 await telegram.disconnect();telegram=null;
 phase='WHATSAPP';
 c.processing();
 const authDir=path.join(state,'whatsapp');
 await new Promise((resolve,reject)=>{
   let socket,finished=false,restarts=0;
   function fail(){if(finished)return;finished=true;try{socket?.end(undefined)}catch{}reject(Error('wa-failed'))}
   async function open(){
     const {state:auth,saveCreds}=await w.useMultiFileAuthState(authDir);let requested=false,saves=Promise.resolve();
     const s=w.default({auth,logger:pino({level:'silent'}),syncFullHistory:false,shouldSyncHistoryMessage:()=>false,markOnlineOnConnect:false});socket=s;
     s.ev.on('creds.update',()=>{saves=saves.then(saveCreds);saves.catch(fail)});
     s.ev.on('connection.update',async ({qr,connection,lastDisconnect})=>{
       if(s!==socket||finished)return;
       try{
         if(qr&&!auth.creds.registered&&!requested){requested=true;c.pair(await s.requestPairingCode(f.bot))}
         if(connection==='open'){
           if((pn(s.user?.id)||pn(s.user?.phoneNumber))!==phoneJid(f.bot))return fail();
           await saves;finished=true;s.end(undefined);resolve();
         }
         if(connection==='close'){await saves;if(lastDisconnect?.error?.output?.statusCode===515&&restarts++<2){await open();return}fail()}
       }catch{fail()}
     });
   }
   open().catch(fail);
 });
 phase='CONFIG_SAVE';
 fs.writeFileSync(path.join(state,'bridge.env'),['WA_OWNER_NUMBER='+f.owner,'WA_BOT_NUMBER='+f.bot,'TG_API_ID='+f.apiId,'TG_API_HASH='+f.apiHash,'STATE_DIR='+state].join('\n')+'\n',{mode:0o600,flag:'wx'});
 fs.writeFileSync(path.join(state,'setup-complete'),'ready\n',{mode:0o600,flag:'wx'});c.complete();
 }catch(e){const code=failure(phase,e);console.error('SETUP_DIAGNOSTIC='+code);c.fail(code)}
 finally{if(telegram)await telegram.disconnect().catch(()=>{})}
}
if(require.main===module){
 process.umask(0o077);
 const tokenHash=process.env.SETUP_TOKEN_HASH,release='/opt/drvo-instinct-bridge/release',state='/var/lib/drvo-instinct-bridge';
 fs.mkdirSync(state,{recursive:true,mode:0o700});
 if(fs.existsSync(path.join(state,'telegram.session'))||fs.existsSync(path.join(state,'bridge.env'))||fs.existsSync(path.join(state,'whatsapp')))throw Error('existing-setup-review-required');
 if(process.argv.includes('--self-test')){
   loadSDK(release).then(({TelegramClient,StringSession})=>{const t=new TelegramClient(new StringSession(''),12345,'a'.repeat(32),{connectionRetries:1});t.setLogLevel('none');console.log('SETUP_SDK_PREFLIGHT_PASS');process.exit(0)}).catch(e=>{console.error('SETUP_DIAGNOSTIC='+failure('SDK',e));process.exit(1)});
 }else{
 const p=createPortal({tokenHash,basePath:process.env.SETUP_BASE_PATH||'/',begin:(f,c)=>connectAccounts(f,c,{release,state})});
 p.server.listen(18439,'127.0.0.1',()=>console.log('SETUP_PORTAL_READY'));
 p.server.on('close',()=>process.exit(0));
 setTimeout(()=>process.exit(0),25*60*1000).unref();
 }
}
module.exports={createPortal,validConfig,hash,errorCode,failure};
