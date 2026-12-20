'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),{createPortal,validConfig,hash}=require('./portal.cjs');
test('short-lived single-use authentication and private configuration',async()=>{
 const t='a'.repeat(64);let captured;
 const p=createPortal({tokenHash:hash(t),begin:async(f,c)=>{captured=f;c.complete()}});
 await new Promise(r=>p.server.listen(0,'127.0.0.1',r));
 const base='http://127.0.0.1:'+p.server.address().port;
 const post=(route,data,cookie)=>fetch(base+route,{method:'POST',redirect:'manual',headers:{'Content-Type':'application/x-www-form-urlencoded',...(cookie?{cookie}:{})},body:new URLSearchParams(data)});
 try{
   let r=await fetch(base);a.equal(r.status,200);a.equal(r.headers.get('cache-control'),'no-store');
   a.equal((await post('/config',{})).status,403);
   a.equal((await post('/login',{token:'wrong'})).status,403);
   r=await post('/login',{token:t});a.equal(r.status,303);const cookie=r.headers.get('set-cookie').split(';')[0];a.match(r.headers.get('set-cookie'),/HttpOnly; Secure; SameSite=Strict/);
   a.equal((await post('/login',{token:t})).status,403);
   let body=await(await fetch(base,{headers:{cookie}})).text();const csrf=body.match(/name="csrf" value="([^"]+)"/)[1];
   const cfg={owner:'15550101010',bot:'15550101011',telegram:'15550101012',apiId:'1234',apiHash:'b'.repeat(32)};
   a.equal((await post('/config',{...cfg,csrf:'bad'},cookie)).status,403);
   a.equal((await post('/config',{...cfg,csrf},cookie)).status,303);
   a.equal(captured.owner,cfg.owner);
   a.match(await(await fetch(base,{headers:{cookie}})).text(),/تم تسجيل الدخول للحسابين/);
 }finally{p.server.close()}
});
test('expiry denies even a correct token',async()=>{let n=0;const p=createPortal({tokenHash:hash('a'),now:()=>n,ttl:10,begin:()=>{}});await new Promise(r=>p.server.listen(0,'127.0.0.1',r));try{n=11;a.equal((await fetch('http://127.0.0.1:'+p.server.address().port)).status,410)}finally{p.server.close()}});
test('phone numbers must differ and API credentials valid',()=>{const c={owner:'15550101010',bot:'15550101010',telegram:'15550101012',apiId:'1234',apiHash:'b'.repeat(32)};a.equal(validConfig(c),false);a.equal(validConfig({...c,bot:'15550101011'}),true)});

test('proxy prefix scopes forms, cookie and redirects',async()=>{
 const token='a'.repeat(64),basePath='/_drvo-instinct-setup/';
 const p=createPortal({tokenHash:hash(token),basePath,begin:()=>{}});
 await new Promise(r=>p.server.listen(0,'127.0.0.1',r));
 const url='http://127.0.0.1:'+p.server.address().port;
 try{
  a.match(await(await fetch(url)).text(),/action="\/_drvo-instinct-setup\/login"/);
  const r=await fetch(url+'/login',{method:'POST',redirect:'manual',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({token})});
  a.equal(r.headers.get('location'),basePath);a.match(r.headers.get('set-cookie'),/Path=\/_drvo-instinct-setup\//);
 }finally{p.server.close()}
});
test('diagnostics allow only approved errors, never raw account values',()=>{
 const {failure,errorCode}=require('./portal.cjs');
 a.equal(failure('TELEGRAM_AUTH',{errorMessage:'API_ID_INVALID'}),'TELEGRAM_AUTH_API_ID_INVALID');
 a.equal(errorCode({errorMessage:'FLOOD_WAIT_123'}),'FLOOD_WAIT');
 a.equal(failure('TELEGRAM_AUTH',new Error('private-value')),'TELEGRAM_AUTH_UNKNOWN');
 a.equal(failure('private-phase',{code:'EACCES'}),'UNKNOWN_EACCES');
});
