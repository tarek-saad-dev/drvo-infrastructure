'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {store,createApp}=require('./app.cjs');
const password='test-only-password-47';
function fixture(t){const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-connect-test-'));const db=store(dir);t.after(()=>{db.close();fs.rmSync(dir,{recursive:true,force:true})});return db}
async function account(db,login){return db.register({invite:db.invite(),login,password,label:login})}
test('registration requires a one-time invite; authentication validates password',async t=>{
 const db=fixture(t), invite=db.invite();
 await assert.rejects(db.register({invite:'f'.repeat(64),login:'bad',label:'Bad',password}));
 const id=await db.register({invite,login:'alice',label:'Alice',password});
 assert.equal(await db.login('alice',password),id);assert.equal(await db.login('alice','wrong'),null);
 await assert.rejects(db.register({invite,login:'bob',label:'Bob',password}));
});
test('tenant numbers and senders stay isolated; primary and bot cannot be added',async t=>{
 const db=fixture(t),a=await account(db,'alice'),b=await account(db,'bobby');
 db.numbers(a,'+201000000001','00201000000002');
 db.numbers(b,'201000000003','201000000004');
 db.add(a,'+201000000005');db.add(b,'201000000006');
 assert.throws(()=>db.add(a,'201000000001'));assert.throws(()=>db.add(a,'201000000002'));
 db.remove(b,'201000000005');
 assert.deepEqual(db.view(a).senders,['201000000005']);assert.deepEqual(db.view(b).senders,['201000000006']);
 db.numbers(a,'201000000005','201000000002');assert.deepEqual(db.view(a).senders,[]);
 assert.equal(db.view(b).bot,'201000000003');
});
test('session tokens are scoped and logout revokes only current session',async t=>{
 const db=fixture(t),a=await account(db,'alice'),b=await account(db,'bobby');
 const s1=db.session(a),s2=db.session(b);assert.equal(db.auth(s1).tenant_id,a);assert.equal(db.auth(s2).tenant_id,b);
 db.logout(s1);assert.equal(db.auth(s1),undefined);assert.equal(db.auth(s2).tenant_id,b);
});
test('HTTP dashboard rejects cross-origin and CSRF, ignores forged tenant ID, and does not expose other tenant',async t=>{
 const db=fixture(t),a=await account(db,'alice'),b=await account(db,'bobby');
 db.numbers(a,'201000000001','201000000002');db.numbers(b,'201000000003','201000000004');
 const s=createApp({db,origin:'http://local.test',secure:true});await new Promise(r=>s.listen(0,'127.0.0.1',r));t.after(()=>new Promise(r=>s.close(r)));
 const base='http://127.0.0.1:'+s.address().port;
 async function post(p,body,cookie,origin='http://local.test'){return fetch(base+p,{method:'POST',redirect:'manual',headers:{'content-type':'application/x-www-form-urlencoded',origin,...(cookie?{cookie}:{})},body:new URLSearchParams(body)})}
 const login=await post('/login',{login:'alice',password});assert.equal(login.status,303);
 const raw=login.headers.get('set-cookie');assert.match(raw,/HttpOnly; SameSite=Strict; Max-Age=43200; Secure/);const cookie=raw.split(';')[0];
 const html=await (await fetch(base+'/',{headers:{cookie}})).text();
 assert.match(html,/201000000001/);assert.doesNotMatch(html,/201000000003/);
 const csrf=html.match(/name="csrf" value="([a-f0-9]{64})"/)[1];
 assert.equal((await post('/add',{number:'201000000009',csrf},cookie,'http://evil.test')).status,403);
 assert.equal((await post('/add',{number:'201000000009',csrf:'f'.repeat(64)},cookie)).status,403);
 assert.equal((await post('/add',{number:'201000000009',csrf,tenant_id:b},cookie)).status,303);
 assert.deepEqual(db.view(a).senders,['201000000009']);assert.deepEqual(db.view(b).senders,[]);
 assert.equal((await post('/logout',{csrf},cookie)).status,303);
 assert.doesNotMatch(await (await fetch(base+'/',{headers:{cookie}})).text(),/201000000001/);
});
test('configuration survives reopening private database',async t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-connect-test-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
 let db=store(dir);const a=await account(db,'alice');db.numbers(a,'201000000001','201000000002');db.add(a,'201000000003');db.close();
 assert.equal(fs.statSync(path.join(dir,'control.sqlite')).mode&0o777,0o600);
 db=store(dir);assert.deepEqual(db.view(a).senders,['201000000003']);db.close();
});
test('one-screen setup and local test report each allowed number without showing live connection',async t=>{
 const db=fixture(t),id=await account(db,'pilot'),other=await account(db,'other');
 db.numbers(other,'201000000008','201000000009');
 const app=createApp({db,origin:'http://local.test'});
 await new Promise(r=>app.listen(0,'127.0.0.1',r));t.after(()=>new Promise(r=>app.close(r)));
 const base='http://127.0.0.1:'+app.address().port;
 const cookie='drvo_connect='+db.session(id);
 async function get(){return (await fetch(base+'/',{headers:{cookie}})).text()}
 const initial=await get(),csrf=initial.match(/name="csrf" value="([a-f0-9]{64})"/)[1];
 assert.match(initial,/جهّز أرقام الربط/);assert.doesNotMatch(initial,/اختبار محاكى<\/button>/);
 async function post(route,body){return fetch(base+route,{method:'POST',redirect:'manual',headers:{cookie,origin:'http://local.test','content-type':'application/x-www-form-urlencoded'},body:new URLSearchParams({csrf,...body})})}
 assert.equal((await post('/test',{})).status,400);
 assert.equal((await post('/numbers',{bot:'201000000001',owner:'201000000002'})).status,303);
 const setup=await get();assert.match(setup,/اختبار محاكى/);assert.match(setup,/غير متصل/);assert.doesNotMatch(setup,/201000000009/);
 assert.equal((await post('/add',{number:'201000000003'})).status,303);
 const result=await post('/test',{tenant_id:other});assert.equal(result.status,200);
 const html=await result.text();assert.match(html,/نجح الاختبار المحاكى لـ 2 رقم/);
 assert.match(html,/لم يُرسل أي شيء إلى تيليجرام أو واتساب/);assert.match(html,/غير متصل/);assert.doesNotMatch(html,/201000000009/);
 const after=await get();assert.doesNotMatch(after,/نجح الاختبار المحاكى/);
 assert.deepEqual(db.view(other).senders,[]);
});
test('HTTPS preview prefixes routes, redirects and cookies; does not enable live pairing',async t=>{
 const db=fixture(t),id=await account(db,'preview');const origin='https://agents.drvotech.com',basePath='/_drvo-connect-preview';
 const s=createApp({db,origin,basePath});await new Promise(r=>s.listen(0,'127.0.0.1',r));t.after(()=>new Promise(r=>s.close(r)));
 const base='http://127.0.0.1:'+s.address().port;
 const tracked=await fetch(base+basePath+'/?utm_source=chatgpt.com');assert.equal(tracked.status,200);
 const page=await tracked.text();
 const join=await fetch(base+basePath+'/register?utm_source=chatgpt.com');assert.equal(join.status,200);assert.match(await join.text(),/كود الدعوة/);
 assert.equal((await fetch(base+basePath+'/invalid?utm_source=chatgpt.com')).status,404);
 assert.match(page,/action="\/_drvo-connect-preview\/login"/);assert.match(page,/href="\/_drvo-connect-preview\/register"/);
 assert.equal((await fetch(base+'/')).status,404);
 const login=await fetch(base+basePath+'/login',{method:'POST',redirect:'manual',headers:{origin,cookie:tracked.headers.get('set-cookie').split(';')[0],'content-type':'application/x-www-form-urlencoded'},body:new URLSearchParams({login:'preview',password,form_csrf:page.match(/name="form_csrf" value="([a-f0-9]{64})"/)[1]})});
 assert.equal(login.status,303);assert.equal(login.headers.get('location'),basePath+'/');assert.match(login.headers.get('set-cookie'),/Path=\/_drvo-connect-preview\/; HttpOnly; SameSite=Strict; Max-Age=43200; Secure/);
 const cookie=login.headers.get('set-cookie').split(';')[0];
 const html=await (await fetch(base+basePath+'/',{headers:{cookie}})).text();
 const csrf=html.match(/name="csrf" value="([a-f0-9]{64})"/)[1];
 const pair=await fetch(base+basePath+'/pair',{method:'POST',redirect:'manual',headers:{origin,cookie,'content-type':'application/x-www-form-urlencoded'},body:new URLSearchParams({csrf})});assert.equal(pair.status,400);
 assert.equal(db.pilotState(id).consented,false);
});


test('mobile preview supports registration with opaque or missing Origin only with CSRF-bound cookie; rejects cross-site',async t=>{
 const db=fixture(t),invite=db.invite(),origin='https://agents.drvotech.com',basePath='/_drvo-connect-preview';
 const app=createApp({db,origin,basePath});await new Promise(r=>app.listen(0,'127.0.0.1',r));t.after(()=>new Promise(r=>app.close(r)));
 const base='http://127.0.0.1:'+app.address().port+basePath;
 const form=await fetch(base+'/register');assert.equal(form.headers.get('referrer-policy'),'same-origin');
 const cookie=form.headers.get('set-cookie').split(';')[0],html=await form.text(),form_csrf=html.match(/name="form_csrf" value="([a-f0-9]{64})"/)[1];
 const data={invite,login:'mobile',password,label:'Mobile',form_csrf};
 async function post(route,body,headers){return fetch(base+route,{method:'POST',redirect:'manual',headers:{'content-type':'application/x-www-form-urlencoded',...headers},body:new URLSearchParams(body)})}
 assert.equal((await post('/register',data,{origin:'null'})).status,403);
 assert.equal((await post('/register',{...data,form_csrf:'0'.repeat(64)},{cookie,origin:'null'})).status,403);
 assert.equal((await post('/register',data,{cookie,origin:'https://evil.test'})).status,403);
 assert.equal((await post('/register',data,{cookie,origin:'null','sec-fetch-site':'cross-site'})).status,403);
 const reg=await post('/register',data,{cookie,origin:'null','sec-fetch-site':'same-origin'});assert.equal(reg.status,303);
 const auth=reg.headers.get('set-cookie').split(';')[0],dashboard=await(await fetch(base+'/',{headers:{cookie:auth}})).text();
 const csrf=dashboard.match(/name="csrf" value="([a-f0-9]{64})"/)[1];assert.match(dashboard,/Mobile/);
 assert.equal((await post('/numbers',{csrf,bot:'201000000001',owner:'201000000002'},{cookie:auth,'sec-fetch-site':'cross-site'})).status,403);
 assert.equal((await post('/numbers',{csrf:'0'.repeat(64),bot:'201000000001',owner:'201000000002'},{cookie:auth})).status,403);
 assert.equal((await post('/numbers',{csrf,bot:'201000000001',owner:'201000000002'},{cookie:auth})).status,303);
 const result=await post('/test',{csrf},{cookie:auth,origin:'null'});assert.equal(result.status,200);assert.match(await result.text(),/نجح الاختبار المحاكى/);
 const loginPage=await fetch(base+'/');const loginCookie=loginPage.headers.get('set-cookie').split(';')[0],loginHtml=await loginPage.text();
 const login=await post('/login',{login:'mobile',password,form_csrf:loginHtml.match(/name="form_csrf" value="([a-f0-9]{64})"/)[1]},{cookie:loginCookie});assert.equal(login.status,303);
});
