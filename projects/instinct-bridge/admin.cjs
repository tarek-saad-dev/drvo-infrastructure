'use strict';
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),crypto=require('node:crypto');
const {phoneJid}=require('./relay.cjs');
const PREFIX='/_drvo-instinct-admin/';
const hash=s=>crypto.createHash('sha256').update(s).digest('hex');
const rand=()=>crypto.randomBytes(32).toString('hex');
const equal=(a,b)=>typeof a==='string'&&typeof b==='string'&&/^[0-9a-f]{64}$/.test(a)&&/^[0-9a-f]{64}$/.test(b)&&crypto.timingSafeEqual(Buffer.from(a),Buffer.from(b));
const esc=v=>String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function createAllowlist({dir,owner,bot}){
 const file=path.join(dir,'allowed-numbers.json');let numbers=new Set([owner]);
 try{const raw=JSON.parse(fs.readFileSync(file,'utf8'));if(!Array.isArray(raw)||raw.length>20)throw Error('invalid-allowlist');for(const n of raw){const j=phoneJid(n);if(j===bot)throw Error('bot-not-allowed');numbers.add(j)}}catch(e){if(e.code!=='ENOENT')throw Error('invalid-allowlist')}
 function save(next){const filename=path.join(dir,'.allowed-'+rand()+'.tmp');try{fs.writeFileSync(filename,JSON.stringify([...next].filter(n=>n!==owner).map(n=>n.split('@')[0]))+'\n',{mode:0o600,flag:'wx'});fs.renameSync(filename,file);numbers=next}finally{try{fs.unlinkSync(filename)}catch(e){if(e.code!=='ENOENT')throw e}}}
 return {has:j=>numbers.has(j),list:()=>[...numbers],add(n){const j=phoneJid(n);if(j===bot)throw Error('bot-not-allowed');if(numbers.has(j))return;if(numbers.size>=20)throw Error('limit');save(new Set([...numbers,j]))},remove(n){const j=phoneJid(n);if(j===owner)throw Error('owner-required');const next=new Set(numbers);next.delete(j);save(next)}};
}
function createAdmin({allowlist,owner,tokenHash,status,messenger,enqueue,now=Date.now}){
 if(!/^[0-9a-f]{64}$/.test(tokenHash))throw Error('invalid-admin-secret');
 let session=null,expires=0,csrf=rand(),attempts=0,reset=0;
 const nonce=rand();
 function page(body){return '<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DRVO Connect | إدارة الأرقام</title><style nonce="'+nonce+'">:root{color-scheme:light}body{font:16px system-ui;background:#edf1f4;color:#203039;margin:0;padding:24px}main{max-width:620px;margin:18px auto}.brand{font-weight:700;color:#28664d;font-size:17px}h1{font-size:30px;margin:10px 0 18px}section{background:white;border:1px solid #d9e2e3;border-radius:16px;padding:18px;margin:14px 0}label{display:block;font-size:14px;color:#465a62;margin:8px 0}input{width:100%;box-sizing:border-box;font:18px system-ui;padding:12px;border:1px solid #aababa;border-radius:8px;direction:ltr}button{font:inherit;border:none;background:#24674d;color:white;padding:10px 15px;border-radius:8px;cursor:pointer}form{margin:8px 0}form.add button{width:100%;margin-top:12px}.entry{display:flex;justify-content:space-between;gap:10px;align-items:center;border-bottom:1px solid #e6edef;padding:10px 0}.num{direction:ltr;display:inline-block;font-weight:600}.delete{background:#fee9e5;color:#9b3527}.muted{color:#5c6d74;font-size:14px}.status{color:#0f7950;font-weight:600}.logout{background:#edf1f4;color:#34444a}.warning{color:#9b5316;line-height:1.6}p{line-height:1.7}</style><main><div class="brand">DRVO Connect</div><h1>إدارة أرقام Instinct</h1>'+body+'</main></html>'}
 function send(res,code,body){res.writeHead(code,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Frame-Options':'DENY','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; style-src 'nonce-"+nonce+"'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"});res.end(page(body))}
 function redirect(res,cookie){res.writeHead(303,{Location:PREFIX,'Cache-Control':'no-store',...(cookie?{'Set-Cookie':cookie}:{})});res.end()}
 function form(action,inner,cls=''){return '<form class="'+cls+'" method="post" action="'+PREFIX+action+'"><input type="hidden" name="csrf" value="'+csrf+'">'+inner+'</form>'}
 function credentialState(h){
  if(!h||h.ok==null)return '<p class="muted">لم يتم فحص بيانات الربط بعد.</p>';
  const when=typeof h.at==='number'?new Date(h.at).toISOString().replace('T',' ').slice(0,16)+' UTC':'—';
  if(h.ok===true)return '<p class="status">بيانات الربط تعمل. آخر فحص: '+esc(when)+'</p>';
  const code=h.code!=null?'كود '+esc(h.code)+(h.subcode!=null?'/'+esc(h.subcode):''):'رمز غير صالح';
  return '<p class="warning">بيانات الربط لا تعمل ('+code+'). الرسائل من Messenger لا تُرسل ولا تُستلم حتى يُستبدل رمز الصفحة. آخر فحص: '+esc(when)+'</p>';
 }
 function messengerPanel(){
 if(!messenger)return '';
 const m=messenger.status();
 if(!m.configured)return '<section><h2>Messenger</h2><p class="muted">اربط صفحة Meta مخصصة لـ Instinct. لا ترسل بيانات الربط في المحادثة.</p>'+form('messenger-config','<label>Facebook Page ID</label><input name="page" required inputmode="numeric"><label>Page Access Token</label><input name="token" type="password" autocomplete="off" required><label>Meta App Secret</label><input name="secret" type="password" autocomplete="off" required><button>حفظ إعدادات Messenger</button>','add')+'</section>';
 return '<section><h2>Messenger</h2><p>Page ID: '+esc(m.page)+'</p>'+credentialState(m.health)+'<label>Callback URL</label><input readonly value="https://agents.drvotech.com/_drvo-instinct-admin/messenger-webhook"><label>Verify Token</label><input readonly value="'+esc(m.verify)+'"><p>بعد تفعيل Webhook للرسائل، أنشئ كود ربط لمستخدم موثوق وأرسله للصفحة من حسابه. الكود صالح لعشر دقائق.</p>'+form('messenger-pair','<button>إنشاء كود ربط</button>')+(m.pair?'<input readonly value="'+esc(m.pair)+'">':'')+'<p>المستخدمون المسموح لهم: '+m.users.length+'</p>'+m.users.map(id=>'<div class="entry"><span class="num">'+esc(id.split(':')[2])+'</span>'+form('messenger-remove','<input type="hidden" name="id" value="'+esc(id)+'"><button class="delete">حذف</button>')+'</div>').join('')+'</section>'+'<section><h2>استبدال رمز الصفحة</h2><p class="warning">الصق رمز صفحة جديد من Meta. نفس الصفحة تبقى مربوطة بنفس المستخدمين؛ صفحة مختلفة تمسح الربط القديم. لا ترسل الرمز في أي محادثة.</p>'+form('messenger-rotate','<label>Facebook Page ID</label><input name="page" value="'+esc(m.page)+'" required inputmode="numeric"><label>Page Access Token</label><input name="token" type="password" autocomplete="off" required><label>Meta App Secret</label><input name="secret" type="password" autocomplete="off" required><button>حفظ الرمز الجديد</button>','add')+'</section>';
 }
 function dashboard(res,notice=''){
 const entries=allowlist.list().map(j=>'<div class="entry"><span class="num">+'+esc(j.split('@')[0])+'</span>'+(j===owner?'<span class="muted">الرقم الرئيسي</span>':form('remove','<input type="hidden" name="number" value="'+esc(j.split('@')[0])+'"><button class="delete">حذف</button>'))+'</div>').join('');
 return send(res,200,'<section><span class="status">'+(status()?'متصل بالحسابين':'غير متصل')+'</span><p class="muted">الأرقام المسموح لها: '+allowlist.list().length+'</p></section>'+(notice?'<section>'+esc(notice)+'</section>':'')+'<section><h2>الأرقام المسموح لها</h2>'+entries+'</section><section><h2>إضافة رقم</h2><p class="warning">الأرقام المضافة تحصل على وصول كامل لنفس حساب Instinct وذاكرته وصلاحياته. أضف أشخاصًا تثق بهم فقط. الرد غير المرتبط بطلب واضح لا يتم إرساله إلى أي مستخدم.</p>'+form('add','<label>رقم دولي بدون +</label><input name="number" required inputmode="numeric" placeholder="201xxxxxxxxx"><button>إضافة الرقم</button>','add')+'</section>'+messengerPanel()+form('logout','<button class="logout">تسجيل الخروج</button>'));
 }
 async function parse(req){let n=0,a=[];for await(const c of req){n+=c.length;if(n>4096)throw Error('body-limit');a.push(c)}return Object.fromEntries(new URLSearchParams(Buffer.concat(a).toString('utf8')))}
 const server=http.createServer(async(req,res)=>{try{
 const route=new URL(req.url,'http://127.0.0.1').pathname;
 if(route==='/messenger-webhook'&&messenger){await messenger.webhook(req,res,enqueue);return;}
 const cookie=(req.headers.cookie||'').split(';').map(x=>x.trim()).find(x=>x.startsWith('drvo_admin='))?.slice(11);
 const authed=session&&now()<expires&&equal(cookie,session);
 if(req.method==='GET'&&route==='/'){if(authed)return dashboard(res);return send(res,200,'<section><label>رمز الدخول الخاص</label><form method="post" action="'+PREFIX+'login"><input name="token" type="password" autocomplete="current-password" required><button style="margin-top:12px">دخول</button></form></section>')}
 if(req.method!=='POST'||!['/login','/add','/remove','/logout','/messenger-config','/messenger-rotate','/messenger-pair','/messenger-remove'].includes(route)||!(req.headers['content-type']||'').startsWith('application/x-www-form-urlencoded'))return send(res,404,'<p>غير متاح.</p>');
 const f=await parse(req);
 if(route==='/login'){if(now()>=reset){attempts=0;reset=now()+60000}if(attempts>=8)return send(res,429,'<p>حاول بعد دقيقة.</p>');if(!equal(hash(f.token||''),tokenHash)){attempts++;return send(res,403,'<p>رمز غير صحيح.</p>')}session=rand();csrf=rand();expires=now()+30*60*1000;return redirect(res,'drvo_admin='+session+'; Path='+PREFIX+'; HttpOnly; Secure; SameSite=Strict; Max-Age=1800')}
 if(!authed||!equal(f.csrf,csrf))return send(res,403,'<p>غير مصرح.</p>');
 if(route==='/logout'){session=null;return redirect(res,'drvo_admin=; Path='+PREFIX+'; HttpOnly; Secure; SameSite=Strict; Max-Age=0')}
 if(route.startsWith('/messenger-')){
  if(!messenger)return send(res,404,'<p>غير متاح.</p>');
  try{if(route==='/messenger-config'){if(messenger.status().configured)throw Error('already-configured');await messenger.configure({page:f.page,token:f.token,secret:f.secret})}else if(route==='/messenger-rotate'){await messenger.rotate({page:f.page,token:f.token,secret:f.secret})}else if(route==='/messenger-pair')messenger.pair();else messenger.remove(f.id);return redirect(res)}catch{return dashboard(res,'تعذر تعديل Messenger. تحقق من إعدادات الصفحة والصلاحيات.')}
 }
 try{if(route==='/add')allowlist.add(f.number);else allowlist.remove(f.number)}catch{return dashboard(res,'تعذر تنفيذ التغيير. تحقق من الرقم وأنه ليس رقم البوت أو الرقم الرئيسي.')}
 return redirect(res);
 }catch{return send(res,400,'<p>تعذر معالجة الطلب.</p>')}});server.requestTimeout=10000;server.headersTimeout=10000;return server;
}
module.exports={createAllowlist,createAdmin,hash,PREFIX};
