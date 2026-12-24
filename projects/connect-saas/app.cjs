'use strict';
// Invite-only, local control-plane preview. No provider credentials or network connections.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {promisify} = require('node:util');
const {DatabaseSync} = require('node:sqlite');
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
 CREATE TABLE IF NOT EXISTS sender(tenant_id TEXT NOT NULL REFERENCES tenant(id), phone TEXT NOT NULL, PRIMARY KEY(tenant_id,phone));
 CREATE TABLE IF NOT EXISTS invite(digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS session(digest TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenant(id), csrf TEXT NOT NULL, expires INTEGER NOT NULL);
 CREATE INDEX IF NOT EXISTS session_tenant ON session(tenant_id,expires);`);
 const q=(sql,...v)=>db.prepare(sql).run(...v), get=(sql,...v)=>db.prepare(sql).get(...v), all=(sql,...v)=>db.prepare(sql).all(...v);
 function tx(fn){db.exec('BEGIN IMMEDIATE');try{const result=fn();db.exec('COMMIT');return result}catch(e){db.exec('ROLLBACK');throw e}}
 return {close:()=>db.close(),invite(){const value=rand();q('DELETE FROM invite WHERE expires<=?',Date.now());q('INSERT INTO invite VALUES(?,?)',hash(value),Date.now()+24*3600000);return value},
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
  numbers(id,rawBot,rawOwner){const bot=number(rawBot),owner=number(rawOwner);if(!phone(bot)||!phone(owner)||bot===owner)throw Error('invalid');tx(()=>{q('UPDATE tenant SET bot=?,owner=? WHERE id=?',bot,owner,id);q('DELETE FROM sender WHERE tenant_id=? AND phone IN (?,?)',id,bot,owner)})},
  add(id,raw){const n=number(raw);tx(()=>{const t=get('SELECT bot,owner FROM tenant WHERE id=?',id);if(!t?.bot||!phone(n)||n===t.bot||n===t.owner)throw Error('invalid');if(get('SELECT 1 FROM sender WHERE tenant_id=? AND phone=?',id,n))return;if(get('SELECT count(*) AS n FROM sender WHERE tenant_id=?',id).n>=19)throw Error('limit');q('INSERT INTO sender VALUES(?,?)',id,n)})},
  remove(id,raw){q('DELETE FROM sender WHERE tenant_id=? AND phone=?',id,number(raw))}
 };
}
const css=`*{box-sizing:border-box}body{margin:0;background:#101820;color:#e9f2f2;font:16px system-ui;line-height:1.6}main{max-width:850px;margin:auto;padding:32px 20px 60px}header{display:flex;justify-content:space-between;align-items:center;margin-bottom:30px}.brand{font-size:19px;font-weight:800;letter-spacing:-.5px}.brand b{color:#7de3c3}h1{font-size:clamp(27px,5vw,42px);line-height:1.3;margin:0 0 10px}h2{font-size:19px;margin:0 0 14px}p{color:#aabcc2;margin:8px 0 20px}section{background:#192630;border:1px solid #31434c;border-radius:16px;padding:20px;margin:14px 0}label{display:block;margin:12px 0 5px;color:#c8d9db;font-size:14px}input{background:#101820;color:white;border:1px solid #465a63;border-radius:9px;width:100%;padding:12px;font:inherit;direction:ltr}button,a.btn{display:inline-block;background:#7de3c3;color:#0d2520;border:none;border-radius:9px;padding:11px 16px;font:inherit;font-weight:700;margin-top:14px;cursor:pointer;text-decoration:none}a{color:#7de3c3}button.alt{background:#263943;color:#e3eef0}button.remove{background:#392b31;color:#ffb7bb;margin:0;padding:6px 10px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.channel{display:flex;justify-content:space-between;align-items:center;gap:8px}.pill{background:#35434a;color:#c8d7db;border-radius:20px;padding:3px 10px;font-size:12px}.line{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #31434c;padding:10px 0;gap:12px}.number{direction:ltr;font-variant-numeric:tabular-nums}.note{border-inline-start:3px solid #f7cd82;padding-inline-start:12px;color:#f7cd82}.login{max-width:480px;margin:auto}form{margin:0}@media(max-width:560px){.grid{grid-template-columns:1fr}main{padding-top:22px}}`;
function createApp({db,origin='http://127.0.0.1:18442',secure=true}){
 const nonce=rand();let pending=0,attempts=0,reset=0;
 const form=(action,body,csrf='')=>`<form method="post" action="/${action}">${csrf?'<input type="hidden" name="csrf" value="'+esc(csrf)+'">':''}${body}</form>`;
 const field=(name,label,attrs='')=>`<label for="${name}">${label}</label><input id="${name}" name="${name}" required ${attrs}>`;
 function page(res,code,body){res.writeHead(code,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'nonce-"+nonce+"'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"});res.end('<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DRVO Connect</title><style nonce="'+nonce+'">'+css+'</style><main><header><div class="brand">DRVO <b>Connect</b></div><span class="pill">Private preview</span></header>'+body+'</main></html>')}
 const cookie=(v,max)=>'drvo_connect='+v+'; Path=/; HttpOnly; SameSite=Strict; Max-Age='+max+(secure?'; Secure':'');
 function redirect(res,loc,c){res.writeHead(303,{Location:loc,'Cache-Control':'no-store',...(c?{'Set-Cookie':c}:{})});res.end()}
 function authPage(res,join=false,code=200,notice=''){page(res,code,'<div class="login"><h1>'+ (join?'أنشئ مساحة عملك':'ربط حساباتك في مكان واحد')+'</h1><p>ربط تيليجرام وواتساب — نسخة تأسيسية خاصة.</p><section>'+ (notice?'<p class="note">'+esc(notice)+'</p>':'')+form(join?'register':'login',(join?field('invite','كود الدعوة','autocomplete="off" type="password" maxlength="64"')+field('label','اسم مساحة العمل','maxlength="80"'): '')+field('login','اسم المستخدم','autocomplete="username" maxlength="40"')+field('password','كلمة المرور','type="password" maxlength="128" autocomplete="'+(join?'new-password':'current-password')+'"')+'<button>'+ (join?'إنشاء الحساب':'دخول')+'</button>')+'<p><a href="'+(join?'/':'/register')+'">'+(join?'لديك حساب؟ ادخل':'معاك دعوة؟ أنشئ حساب')+'</a></p></section></div>')}
 function dashboard(res,a,code=200,notice=''){const t=db.view(a.tenant_id);page(res,code,'<h1>'+esc(t.label)+'</h1><p>جهّز أرقام الربط المخصصة لحسابك.</p>'+(notice?'<p class="note">'+esc(notice)+'</p>':'')+'<div class="grid"><section><div class="channel"><h2>Telegram</h2><span class="pill">غير متصل</span></div><p>Instinct • في انتظار موصل معتمد</p></section><section><div class="channel"><h2>WhatsApp</h2><span class="pill">غير متصل</span></div><p>رقم مستقل لكل مساحة عمل</p></section></div><section><h2>إعداد أرقام الربط</h2>'+form('numbers','<div class="grid"><div>'+field('bot','رقم واتساب المخصص للبوت','inputmode="tel" maxlength="18" value="'+esc(t.bot||'')+'"')+'</div><div>'+field('owner','رقمك الرئيسي','inputmode="tel" maxlength="18" value="'+esc(t.owner||'')+'"')+'</div></div><button>حفظ الإعدادات</button>',a.csrf)+'</section><section><h2>الأرقام المسموح لها</h2>'+(t.owner?'<div class="line"><span class="number">+'+esc(t.owner)+'</span><span>الرئيسي</span></div>':'<p>حدد رقمك الرئيسي أولًا.</p>')+t.senders.map(n=>'<div class="line"><span class="number">+'+esc(n)+'</span>'+form('remove','<input type="hidden" name="number" value="'+esc(n)+'"><button class="remove">حذف</button>',a.csrf)+'</div>').join('')+(t.owner?form('add',field('number','إضافة رقم دولي','inputmode="tel" maxlength="18"')+'<button>إضافة الرقم</button>',a.csrf):'')+'</section><p class="note">الإعدادات محفوظة فقط؛ لا يوجد اتصال فعلي أو نقل رسائل في هذه النسخة. لا تدخل أكواد تسجيل دخول تيليجرام أو واتساب هنا.</p>'+form('logout','<button class="alt">تسجيل الخروج</button>',a.csrf))}
 const server=http.createServer(async(req,res)=>{try{
  const route=req.url, value=(req.headers.cookie||'').split(';').map(s=>s.trim()).find(s=>s.startsWith('drvo_connect='))?.slice(13), a=db.auth(value);
  if(req.method==='GET'){if(route==='/')return a?dashboard(res,a):authPage(res);if(route==='/register')return a?redirect(res,'/'):authPage(res,true);return page(res,404,'<p>غير متاح.</p>')}
  if(req.method!=='POST'||req.headers.origin!==origin||!(req.headers['content-type']||'').startsWith('application/x-www-form-urlencoded'))return page(res,403,'<p>طلب غير صالح.</p>');
  let chunks=[],len=0;for await(const c of req){len+=c.length;if(len>4096){res.writeHead(413);return res.end()}chunks.push(c)}
  const f=Object.fromEntries(new URLSearchParams(Buffer.concat(chunks).toString('utf8')));
  if(route==='/login'||route==='/register'){
   if(Date.now()>reset){attempts=0;reset=Date.now()+60000}if(++attempts>20||pending>=2)return page(res,429,'<p>حاول بعد دقيقة.</p>');
   pending++;try{let id=route==='/register'?await db.register(f):await db.login(f.login,f.password);if(!id)throw Error('invalid');return redirect(res,'/',cookie(db.session(id),TTL/1000))}catch{return authPage(res,route==='/register',403,'تعذر تسجيل الدخول أو إنشاء الحساب. تحقق من البيانات.')}finally{pending--}
  }
  if(!a||!token(f.csrf)||!crypto.timingSafeEqual(Buffer.from(f.csrf),Buffer.from(a.csrf)))return page(res,403,'<p>غير مصرح.</p>');
  try{if(route==='/numbers')db.numbers(a.tenant_id,f.bot,f.owner);else if(route==='/add')db.add(a.tenant_id,f.number);else if(route==='/remove')db.remove(a.tenant_id,f.number);else if(route==='/logout'){db.logout(value);return redirect(res,'/',cookie('',0))}else return page(res,404,'<p>غير متاح.</p>')}catch{return dashboard(res,a,400,'راجع الأرقام والحد المسموح.')}
  return redirect(res,'/');
 }catch{return page(res,400,'<p>تعذر تنفيذ الطلب.</p>')}});
 server.requestTimeout=10000;server.headersTimeout=10000;server.maxConnections=50;return server;
}
if(require.main===module){
 process.umask(0o077);
 const dir=process.env.CONNECT_STATE_DIR;if(!dir||!path.isAbsolute(dir))throw Error('absolute-private-state-dir-required');
 const db=store(dir);
 if(process.argv[2]==='invite'){if(!process.stdout.isTTY)throw Error('private-terminal-required');console.log(db.invite());db.close()}
 else{const s=createApp({db,secure:false});s.listen(18442,'127.0.0.1',()=>console.log('DRVO Connect private preview: 127.0.0.1:18442'));s.on('close',()=>db.close());}
}
module.exports={store,createApp};
