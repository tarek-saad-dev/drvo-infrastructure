'use strict';
// Invite-only, local control-plane preview. No provider credentials or network connections.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {promisify} = require('node:util');
const {DatabaseSync} = require('node:sqlite');
const {testRoute} = require('./preview-test.cjs');
const scrypt = promisify(crypto.scrypt);
const rand = () => crypto.randomBytes(32).toString('hex');
const hash = x => crypto.createHash('sha256').update(x).digest('hex');
const esc = x => String(x ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const token = x => typeof x==='string' && /^[a-f0-9]{64}$/.test(x);
const username = x => typeof x==='string' && /^[a-z0-9][a-z0-9_.-]{2,39}$/.test(x);
const number = x => typeof x==='string' ? x.trim().replace(/^[+]|^00/,'') : '';
const phone = x => /^[1-9][0-9]{7,14}$/.test(x);
const MAX_SESSIONS=5, TTL=12*60*60*1000;
function store(dir){
 fs.mkdirSync(dir,{recursive:true,mode:0o700});
 if(!fs.lstatSync(dir).isDirectory()||(fs.statSync(dir).mode&0o077))throw Error('private-state-required');
 const filename=path.join(dir,'control.sqlite');
 if(fs.existsSync(filename) && (!fs.lstatSync(filename).isFile()||(fs.statSync(filename).mode&0o077)))throw Error('private-db-required');
 const old=process.umask(0o077);let db;
 try{db=new DatabaseSync(filename);}finally{process.umask(old)}
 db.exec(`PRAGMA foreign_keys=ON;
 CREATE TABLE IF NOT EXISTS tenant(id TEXT PRIMARY KEY, login TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, verifier TEXT NOT NULL, label TEXT NOT NULL, bot TEXT, owner TEXT);
 CREATE TABLE IF NOT EXISTS pilot_consent(tenant_id TEXT PRIMARY KEY REFERENCES tenant(id), consented_at INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS pilot_runtime_state(tenant_id TEXT PRIMARY KEY REFERENCES tenant(id), desired_running INTEGER NOT NULL DEFAULT 0);
 CREATE TABLE IF NOT EXISTS verified_binding(tenant_id TEXT PRIMARY KEY REFERENCES tenant(id), telegram_id TEXT UNIQUE NOT NULL, whatsapp_number TEXT UNIQUE NOT NULL);
 CREATE TABLE IF NOT EXISTS sender(tenant_id TEXT NOT NULL REFERENCES tenant(id), phone TEXT NOT NULL, PRIMARY KEY(tenant_id,phone));
 CREATE TABLE IF NOT EXISTS invite(digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS session(digest TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenant(id), csrf TEXT NOT NULL, expires INTEGER NOT NULL);
 CREATE INDEX IF NOT EXISTS session_tenant ON session(tenant_id,expires);`);
 const q=(sql,...v)=>db.prepare(sql).run(...v), get=(sql,...v)=>db.prepare(sql).get(...v), all=(sql,...v)=>db.prepare(sql).all(...v);
 function tx(fn){db.exec('BEGIN IMMEDIATE');try{const result=fn();db.exec('COMMIT');return result}catch(e){db.exec('ROLLBACK');throw e}}
 return {close:()=>db.close(),importInvite(digest,expires){if(!token(digest)||!Number.isSafeInteger(expires)||expires<=Date.now()||expires>Date.now()+86400000)throw Error('invalid-invite');q('INSERT OR IGNORE INTO invite VALUES(?,?)',digest,expires)},invite(){const value=rand();q('DELETE FROM invite WHERE expires<=?',Date.now());q('INSERT INTO invite VALUES(?,?)',hash(value),Date.now()+24*3600000);return value},
  async register({invite,login,password,label}){
   if(!token(invite)||!username(login)||typeof password!=='string'||password.length<12||password.length>128||!label||label.length>80)throw Error('invalid');
   if(!get('SELECT 1 FROM invite WHERE digest=? AND expires>?',hash(invite),Date.now()))throw Error('invalid');
   const salt=rand(), verifier=(await scrypt(password,salt,64)).toString('hex'),id=crypto.randomUUID();
   return tx(()=>{if(!q('DELETE FROM invite WHERE digest=? AND expires>?',hash(invite),Date.now()).changes)throw Error('invalid');q('INSERT INTO tenant VALUES(?,?,?,?,?,NULL,NULL)',id,login,salt,verifier,label);return id});
  },
  async login(login,password){
   if(!username(login)||typeof password!=='string'||password.length>128)return null;
   const t=get('SELECT id,salt,verifier FROM tenant WHERE login=?',login);
   const result=await scrypt(password,t?.salt||'0'.repeat(64),64);
   return t&&crypto.timingSafeEqual(result,Buffer.from(t.verifier,'hex'))?t.id:null;
  },
  session(id){const value=rand(),csrf=rand(),now=Date.now();tx(()=>{
   q('DELETE FROM session WHERE expires<=?',now);
   q('DELETE FROM session WHERE digest IN (SELECT digest FROM session WHERE tenant_id=? ORDER BY expires DESC LIMIT -1 OFFSET ?)',id,MAX_SESSIONS-1);
   q('INSERT INTO session VALUES(?,?,?,?)',hash(value),id,csrf,now+TTL)
  });return value},
  auth(value){return token(value)?get('SELECT tenant_id,csrf FROM session WHERE digest=? AND expires>?',hash(value),Date.now()):null},
  logout(value){if(token(value))q('DELETE FROM session WHERE digest=?',hash(value))},
  view(id){const t=get('SELECT label,login,bot,owner FROM tenant WHERE id=?',id);if(!t)throw Error('not-found');return {...t,senders:all('SELECT phone FROM sender WHERE tenant_id=? ORDER BY phone',id).map(x=>x.phone)}},
  pilotState(id){const row=get('SELECT consented_at FROM pilot_consent WHERE tenant_id=?',id);return {consented:!!row}},
  consentPilot(id){const cfg=get('SELECT owner,bot FROM tenant WHERE id=?',id);if(!cfg?.owner||!cfg.bot)throw Error('numbers-required');q('INSERT INTO pilot_consent VALUES(?,?) ON CONFLICT(tenant_id) DO UPDATE SET consented_at=excluded.consented_at',id,Date.now())},
  withdrawPilot(id){q('DELETE FROM pilot_consent WHERE tenant_id=?',id);q('DELETE FROM pilot_runtime_state WHERE tenant_id=?',id)},
  setDesiredRunning(id,running){q('INSERT INTO pilot_runtime_state VALUES(?,?) ON CONFLICT(tenant_id) DO UPDATE SET desired_running=excluded.desired_running',id,running?1:0)},
  desiredRunningTenants(){return all('SELECT tenant_id FROM pilot_runtime_state WHERE desired_running=1').map(x=>x.tenant_id)},
  binding(id){return get('SELECT telegram_id AS telegramId, whatsapp_number AS whatsappNumber FROM verified_binding WHERE tenant_id=?',id)||null},
  unlinkVerifiedAccounts(id){q('DELETE FROM verified_binding WHERE tenant_id=?',id);q('DELETE FROM pilot_runtime_state WHERE tenant_id=?',id)},
  bindVerifiedAccounts(id,tg,wa){
   if(typeof tg!=='string'||! /^[1-9][0-9]{0,20}$/.test(tg)||!phone(wa))throw Error('invalid-identity');
   tx(()=>{
    const t=get('SELECT bot FROM tenant WHERE id=?',id);
    if(t?.bot!==wa)throw Error('wrong-whatsapp-account');
    const existing=get('SELECT telegram_id,whatsapp_number FROM verified_binding WHERE tenant_id=?',id);
    if(existing){if(existing.telegram_id!==tg||existing.whatsapp_number!==wa)throw Error('binding-change-requires-unlink');return}
    q('INSERT INTO verified_binding VALUES(?,?,?)',id,tg,wa);
   });
  },
  numbers(id,rawBot,rawOwner){const bot=number(rawBot),owner=number(rawOwner);if(!phone(bot)||!phone(owner)||bot===owner)throw Error('invalid');tx(()=>{const binding=get('SELECT whatsapp_number FROM verified_binding WHERE tenant_id=?',id);if(binding&&binding.whatsapp_number!==bot)throw Error('binding-change-requires-unlink');q('UPDATE tenant SET bot=?,owner=? WHERE id=?',bot,owner,id);q('DELETE FROM sender WHERE tenant_id=? AND phone IN (?,?)',id,bot,owner)})},
  add(id,raw){const n=number(raw);tx(()=>{const t=get('SELECT bot,owner FROM tenant WHERE id=?',id);if(!t?.bot||!phone(n)||n===t.bot||n===t.owner)throw Error('invalid');if(get('SELECT 1 FROM sender WHERE tenant_id=? AND phone=?',id,n))return;if(get('SELECT count(*) AS n FROM sender WHERE tenant_id=?',id).n>=19)throw Error('limit');q('INSERT INTO sender VALUES(?,?)',id,n)})},
  remove(id,raw){q('DELETE FROM sender WHERE tenant_id=? AND phone=?',id,number(raw))}
 };
}
const css=`*{box-sizing:border-box}body{margin:0;background:#f4f7f6;color:#152a26;font:16px system-ui;line-height:1.6}main{max-width:680px;margin:auto;padding:24px 18px 48px}header{display:flex;justify-content:space-between;align-items:center;margin-bottom:30px}.brand{font-size:21px;font-weight:800;letter-spacing:-.6px;direction:ltr}.brand b{color:#0d795b}h1{font-size:clamp(27px,5vw,36px);line-height:1.3;margin:0 0 8px}h2{font-size:19px;margin:0 0 10px}p{color:#576d65;margin:8px 0 18px}section{background:white;border:1px solid #d8e5df;border-radius:16px;padding:20px;margin:12px 0}label{display:block;margin:12px 0 5px;color:#445d54;font-size:14px}input{background:#fff;color:#152a26;border:1px solid #b8cdc3;border-radius:9px;width:100%;padding:12px;font:inherit;direction:ltr}button,a.btn{display:inline-block;background:#096747;color:white;border:none;border-radius:9px;padding:12px 16px;font:inherit;font-weight:700;margin-top:14px;cursor:pointer;text-decoration:none}button.primary{width:100%}a{color:#096747}button.alt{background:#e7eeeb;color:#28453b}button.remove{background:#fff0ef;color:#a13936;margin:0;padding:6px 12px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.channels{display:flex;align-items:center;justify-content:center;gap:12px;padding:18px 0}.channel{display:flex;flex:1;align-items:center;gap:10px}.mark{width:42px;height:42px;display:grid;place-items:center;border-radius:11px;background:#e8f4ff;color:#1769a4;font-weight:800}.mark.wa{background:#e4f6ea;color:#128447}.channel small{display:block;color:#647971}.link{color:#73857e;font-size:23px}.pill{background:#e9efec;color:#4c6259;border-radius:20px;padding:4px 10px;font-size:12px}.line{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #e5ece8;padding:10px 0;gap:12px}.number{direction:ltr;font-variant-numeric:tabular-nums}.note{color:#785c21;background:#fff7df;border-radius:10px;padding:12px;margin:12px 0}.good{color:#07543a;background:#e7f6ec;border-radius:10px;padding:12px;margin:12px 0}.login{max-width:420px;margin:auto}form{margin:0}details summary{cursor:pointer;font-weight:700;color:#096747}details[open] summary{margin-bottom:12px}input[type=checkbox]{width:auto}.logout{display:flex;justify-content:flex-end}button:focus-visible,input:focus-visible,summary:focus-visible,a:focus-visible{outline:3px solid #69c3a5;outline-offset:3px}@media(max-width:460px){.grid{grid-template-columns:1fr}main{padding-top:18px}.channel{gap:6px}.mark{width:34px;height:34px;font-size:13px}.channels{gap:6px}.channel strong{font-size:14px}.channel small{font-size:11px}section{padding:15px}}`;
function createApp({db,origin='http://127.0.0.1:18442',secure=true,basePath='',pairing=null,runtime=null,providerAuthorized=()=>false,unlink=null,hasSession=null}){
 if(basePath!==''&&!/^\/[a-z0-9_-]+$/.test(basePath))throw Error('invalid-preview-prefix');
 const url=loc=>basePath+loc;
 const paired=id=>hasSession?Boolean(hasSession(id)):Boolean(db.binding?.(id));
 const nonce=rand(), formKey=crypto.randomBytes(32);let pending=0,attempts=0,reset=0,testing=false;
 const equalToken=(a,b)=>token(a)&&token(b)&&crypto.timingSafeEqual(Buffer.from(a),Buffer.from(b));
 const cookieValue=(req,name)=>(req.headers.cookie||'').split(';').map(s=>s.trim()).find(s=>s.startsWith(name+'='))?.slice(name.length+1);
 const signForm=id=>crypto.createHmac('sha256',formKey).update(id).digest('hex');
 const formCookie=id=>'drvo_connect_form='+id+'; Path='+url('/')+'; HttpOnly; SameSite=Strict; Max-Age=900'+(secure?'; Secure':'');
 const form=(action,body,csrf='')=>`<form method="post" action="${url('/'+action)}">${csrf?'<input type="hidden" name="csrf" value="'+esc(csrf)+'">':''}${body}</form>`;
 const field=(name,label,attrs='')=>`<label for="${name}">${label}</label><input id="${name}" name="${name}" required ${attrs}>`;
 const badge=(pairing||runtime)?'ربط خاص':'نسخة تجريبية';
 function page(res,code,body){res.writeHead(code,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':basePath?'same-origin':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'nonce-"+nonce+"'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"});res.end('<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DRVO Connect</title><style nonce="'+nonce+'">'+css+'</style><main><header><div class="brand">DRVO <b>Connect</b></div><span class="pill">'+badge+'</span></header>'+body+'</main></html>')}
 const cookie=(v,max)=>'drvo_connect='+v+'; Path='+url('/')+'; HttpOnly; SameSite=Strict; Max-Age='+max+(secure?'; Secure':'');
 function redirect(res,loc,c){res.writeHead(303,{Location:url(loc),'Cache-Control':'no-store',...(c?{'Set-Cookie':c}:{})});res.end()}
 function authPage(res,join=false,code=200,notice=''){const formId=rand();if(basePath)res.setHeader('Set-Cookie',formCookie(formId));const intro=(pairing||runtime)?'ربط تيليجرام (Instinct) وواتساب لحسابك بشكل مستقل. استخدم كلمة مرور جديدة خاصة بالمنصة.':'ربط تيليجرام وواتساب — تجربة محاكاة فقط. استخدم بيانات وأرقامًا تجريبية وكلمة مرور جديدة غير مستخدمة في حساباتك.';page(res,code,'<div class="login"><h1>'+ (join?'أنشئ مساحة عملك':'ربط حساباتك في مكان واحد')+'</h1><p>'+intro+'</p><section>'+ (notice?'<p class="note">'+esc(notice)+'</p>':'')+form(join?'register':'login',(basePath?'<input type="hidden" name="form_csrf" value="'+signForm(formId)+'">':'')+(join?field('invite','كود الدعوة','autocomplete="off" type="password" maxlength="64"')+field('label','اسم مساحة العمل','maxlength="80"'): '')+field('login','اسم المستخدم','autocomplete="username" maxlength="40"')+field('password','كلمة المرور','type="password" maxlength="128" autocomplete="'+(join?'new-password':'current-password')+'"')+'<button>'+ (join?'إنشاء الحساب':'دخول')+'</button>')+'<p><a href="'+url(join?'/':'/register')+'">'+(join?'لديك حساب؟ ادخل':'معاك دعوة؟ أنشئ حساب')+'</a></p></section></div>')}
 function dashboard(res,a,code=200,notice='',result=null){
  const t=db.view(a.tenant_id),configured=Boolean(t.owner&&t.bot);
  const fields=form('numbers','<div class="grid"><div>'+field('bot','رقم البوت على واتساب','type="tel" autocomplete="tel" inputmode="tel" maxlength="18" placeholder="+20..." value="'+esc(t.bot||'')+'"')+'</div><div>'+field('owner','رقمك الشخصي','type="tel" inputmode="tel" maxlength="18" placeholder="+20..." value="'+esc(t.owner||'')+'"')+'</div></div><button class="primary">حفظ الأرقام</button>',a.csrf);
  const phase=runtime?.status(a.tenant_id)||'stopped',live=phase==='connected',reconnecting=phase==='reconnecting',consented=db.pilotState(a.tenant_id).consented,approved=secure&&providerAuthorized(a.tenant_id),isPaired=paired(a.tenant_id);
  const channelLabel=live?'متصل':reconnecting?'جاري إعادة الاتصال...':phase==='starting'?'جاري الاتصال...':phase==='stopping'?'جاري الإيقاف...':isPaired?'مربوط (متوقف)':'غير متصل';
  const status='<section><div class="channels"><div class="channel"><span class="mark">TG</span><div><strong>Telegram</strong><small>'+channelLabel+'</small></div></div><span class="link" aria-hidden="true">⇄</span><div class="channel"><span class="mark wa">WA</span><div><strong>WhatsApp</strong><small>'+channelLabel+'</small></div></div></div>'+(live?'<p class="good">الربط متصل ويعمل الآن.</p>':reconnecting?'<p class="note">انقطع الاتصال مؤقتًا — جاري إعادة الاتصال تلقائيًا...</p>':!approved?'<p class="note">الربط المباشر غير متاح في النسخة التجريبية. لا يتم إرسال رسائل حقيقية.</p>':isPaired?'<p>تم ربط الحسابين. اضغط تشغيل الاتصال لبدء إرسال واستقبال الرسائل.</p>':'<p>يمكنك بدء الربط بنفسك.</p>')+'</section>';
  const pilot=configured&&(!basePath||Boolean(pairing||runtime))?'<section><h2>ربط حساباتي</h2>'+(!consented?form('consent','<label><input type="checkbox" name="accept" value="yes" required> أوافق على ربط حساباتي التي أملكها فقط، وأفهم أن الجلسة تتعامل مع الرسائل نيابة عني، ولا أضيف أرقام أشخاص آخرين إلا بموافقتهم.</label><button class="primary">متابعة</button>',a.csrf):'<p>تم تسجيل موافقتك. يمكنك إيقاف الربط في أي وقت.</p>'+ (approved&&pairing&&!live&&!reconnecting&&!isPaired?form('pair','<button class="primary">ربط تيليجرام وواتساب</button>',a.csrf):'')+(approved&&runtime&&(isPaired||live||phase!=='stopped')?(live||reconnecting?form('stop','<button class="alt">إيقاف الاتصال</button>',a.csrf):phase==='stopped'?form('start','<button class="primary">تشغيل الاتصال</button>',a.csrf):'<p>جاري تغيير الحالة...</p>'):'')+(approved&&unlink&&isPaired&&!live&&!reconnecting?form('unlink','<button class="remove">فك الربط وإعادة الإعداد</button>',a.csrf):'')+form('withdraw','<button class="remove">إلغاء الموافقة وإيقاف الاتصال</button>',a.csrf))+'</section>':'';

  const numbers='<section><h2>الأرقام المسموح لها</h2><div class="line"><span class="number">+'+esc(t.owner)+'</span><span>الرئيسي</span></div>'+t.senders.map(n=>'<div class="line"><span class="number">+'+esc(n)+'</span>'+form('remove','<input type="hidden" name="number" value="'+esc(n)+'"><button class="remove">حذف</button>',a.csrf)+'</div>').join('')+form('add',field('number','رقم إضافي','type="tel" inputmode="tel" maxlength="18" placeholder="+20..."')+'<button class="alt">إضافة رقم</button>',a.csrf)+'</section>';
  const setup=configured?'<section><h2>اختبار الربط</h2><p>اختبر توجيه الرسالة والرد لكل رقم داخل المنصة فقط.</p>'+(result?'<p class="good" role="status">نجح الاختبار المحاكى لـ '+result.count+' رقم. لم يُرسل أي شيء إلى تيليجرام أو واتساب.</p>':'')+form('test','<button class="primary">اختبار محاكى</button>',a.csrf)+'</section>'+numbers+'<section><details><summary>تعديل أرقام الربط</summary>'+fields+'</details></section>':'<section><h2>جهّز أرقام الربط</h2><p>رقم مخصص للبوت ورقم مختلف تبعت منه.</p>'+fields+'</section>';
  page(res,code,'<h1>'+esc(t.label)+'</h1><p>ربط Telegram وWhatsApp</p>'+(notice?'<p class="note" role="alert">'+esc(notice)+'</p>':'')+status+pilot+setup+'<div class="logout">'+form('logout','<button class="alt">تسجيل الخروج</button>',a.csrf)+'</div>')
 }
 const server=http.createServer(async(req,res)=>{try{
  const pathname=req.url.split('?',1)[0];
  if(basePath&&!pathname.startsWith(basePath+'/'))return page(res,404,'<p>غير متاح.</p>');
  const route=pathname.slice(basePath.length), value=cookieValue(req,'drvo_connect'), a=db.auth(value);
  if(route.startsWith('/_pair_')){
   if(!a||(req.method!=='GET'&&(req.method!=='POST'||req.headers.origin!==origin)))return page(res,403,'<p>غير مصرح.</p>');
   if(pairing?.handle(req,res,a.tenant_id))return;return page(res,404,'<p>غير متاح.</p>');
  }
  if(req.method==='GET'){if(route==='/')return a?dashboard(res,a):authPage(res);if(route==='/register')return a?redirect(res,'/'):authPage(res,true);return page(res,404,'<p>غير متاح.</p>')}
  const authRoute=route==='/login'||route==='/register';
  const opaqueOrigin=basePath&&(req.headers.origin===undefined||req.headers.origin==='null')&&[undefined,'same-origin','none'].includes(req.headers['sec-fetch-site']);
  const validOrigin=req.headers.origin===origin||opaqueOrigin;
  if(req.method!=='POST'||!validOrigin||!(req.headers['content-type']||'').startsWith('application/x-www-form-urlencoded')){
   if(authRoute&&req.method==='POST')return authPage(res,route==='/register',403,'تعذر التحقق من الطلب. افتح الصفحة من جديد وأعد المحاولة.');
   return page(res,403,'<p>طلب غير صالح. افتح الصفحة من جديد وأعد المحاولة.</p>');
  }
  let chunks=[],len=0;for await(const c of req){len+=c.length;if(len>4096){res.writeHead(413);return res.end()}chunks.push(c)}
  const f=Object.fromEntries(new URLSearchParams(Buffer.concat(chunks).toString('utf8')));
  if(authRoute){
   if(basePath){const formId=cookieValue(req,'drvo_connect_form');if(!token(formId)||!equalToken(f.form_csrf,signForm(formId)))return authPage(res,route==='/register',403,'انتهت صلاحية النموذج. أعد إدخال البيانات وحاول مرة أخرى.');}
   if(Date.now()>reset){attempts=0;reset=Date.now()+60000}if(++attempts>20||pending>=2)return page(res,429,'<p>حاول بعد دقيقة.</p>');
   pending++;try{let id=route==='/register'?await db.register(f):await db.login(f.login,f.password);if(!id)throw Error('invalid');return redirect(res,'/',cookie(db.session(id),TTL/1000))}catch{return authPage(res,route==='/register',403,'تعذر تسجيل الدخول أو إنشاء الحساب. تحقق من البيانات.')}finally{pending--}
  }
  if(!a||!equalToken(f.csrf,a.csrf))return page(res,403,'<p>غير مصرح.</p>');
  try{
   if(route==='/consent'){if(f.accept!=='yes')throw Error('consent-required');db.consentPilot(a.tenant_id)}
   else if(route==='/withdraw'){db.withdrawPilot(a.tenant_id);pairing?.cancel(a.tenant_id);await runtime?.stop(a.tenant_id)}
   else if(route==='/pair'){if(!secure||!pairing||!providerAuthorized(a.tenant_id)||!db.pilotState(a.tenant_id).consented)throw Error('pilot-not-authorized');if(paired(a.tenant_id))throw Error('already-paired');return redirect(res,pairing.issue(a.tenant_id))}
   else if(route==='/start'){if(!secure||!runtime||!providerAuthorized(a.tenant_id)||!db.pilotState(a.tenant_id).consented)throw Error('pilot-not-authorized');if(!paired(a.tenant_id))throw Error('pairing-required');await runtime.start(a.tenant_id);db.setDesiredRunning(a.tenant_id,true)}
   else if(route==='/stop'){db.setDesiredRunning(a.tenant_id,false);await runtime?.stop(a.tenant_id)}
   else if(route==='/unlink'){if(!secure||!unlink||!providerAuthorized(a.tenant_id))throw Error('unlink-not-available');await unlink(a.tenant_id)}
   else if(route==='/test'){
   if(testing)return dashboard(res,a,429,'هناك اختبار قيد التشغيل. حاول بعد لحظات.');
   testing=true;try{return dashboard(res,a,200,'',await testRoute({db,tenantId:a.tenant_id}))}catch{return dashboard(res,a,400,'تعذر الاختبار المحاكى. تأكد من حفظ الأرقام.')}finally{testing=false}
  }else if(route==='/numbers'){const before=db.view(a.tenant_id);if(before.bot!==number(f.bot)||before.owner!==number(f.owner)){db.withdrawPilot(a.tenant_id);pairing?.cancel(a.tenant_id);await runtime?.stop(a.tenant_id)}db.numbers(a.tenant_id,f.bot,f.owner);}else if(route==='/add')db.add(a.tenant_id,f.number);else if(route==='/remove')db.remove(a.tenant_id,f.number);else if(route==='/logout'){db.logout(value);return redirect(res,'/',cookie('',0))}else return page(res,404,'<p>غير متاح.</p>')}catch(err){
   const notices={'pairing-required':'اربط حساب تيليجرام وواتساب أولًا قبل تشغيل الاتصال.','already-paired':'الحساب مربوط بالفعل. فك الربط أولًا لإعادة الإعداد.','binding-change-requires-unlink':'لتغيير رقم البوت، فك الربط الحالي أولًا ثم احفظ الرقم الجديد.','pilot-start-failed':'تعذر تشغيل الاتصال. تأكد من اكتمال الربط وصلاحية الجلسة.','pairing-busy':'هناك جلسة ربط مفتوحة بالفعل. أكملها أو أعد المحاولة بعد قليل.','worker-still-running':'أوقف الاتصال أولًا قبل فك الربط.'};
   return dashboard(res,a,400,notices[err?.message]||'راجع الأرقام والحد المسموح.');
  }
  return redirect(res,'/');
 }catch{return page(res,400,'<p>تعذر تنفيذ الطلب.</p>')}});
 server.requestTimeout=10000;server.headersTimeout=10000;server.maxConnections=50;return server;
}
if(require.main===module){
 process.umask(0o077);
 const dir=process.env.CONNECT_STATE_DIR;if(!dir||!path.isAbsolute(dir))throw Error('absolute-private-state-dir-required');
 const db=store(dir);
 if(process.argv[2]==='invite'){if(!process.stdout.isTTY)throw Error('private-terminal-required');console.log(db.invite());db.close()}
 else if(process.argv[2]==='import-preview-invite'){
  const [digest,expires]=process.argv.slice(3);db.importInvite(digest,Number(expires));db.close();
 }
 else if(process.argv[2]==='preview-https'){
  const origin='https://agents.drvotech.com',basePath='/_drvo-connect-preview';
  const s=createApp({db,origin,basePath,secure:true});s.listen(18442,'127.0.0.1',()=>console.log('DRVO Connect HTTPS simulation preview ready'));s.on('close',()=>db.close());
 }
 else{const s=createApp({db,secure:false});s.listen(18442,'127.0.0.1',()=>console.log('DRVO Connect private preview: 127.0.0.1:18442'));s.on('close',()=>db.close());}
}
module.exports={store,createApp};
