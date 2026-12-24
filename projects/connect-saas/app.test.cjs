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
