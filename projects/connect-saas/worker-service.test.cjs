'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto');
const {readSystemdKey,serviceConfig}=require('./worker-service.cjs');
test('worker service config uses fixed slot paths and rejects traversal',()=>{
 const env={CONNECT_WORKER_SLOT:'abcdef123456',CONNECT_TENANT_ID:crypto.randomUUID()};
 assert.equal(serviceConfig(env).stateRoot,'/var/lib/drvo-connect-worker-abcdef123456/sessions');
 assert.throws(()=>serviceConfig({...env,CONNECT_WORKER_SLOT:'../other'}),/invalid-worker-config/);
});
test('worker credential needs restricted regular 32-byte key file',t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-key-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
 const file=path.join(dir,'vault-key'),key=crypto.randomBytes(32);
 fs.writeFileSync(file,key,{mode:0o400});assert.deepEqual(readSystemdKey(dir),key);
 fs.chmodSync(file,0o644);assert.throws(()=>readSystemdKey(dir),/invalid-worker-credential/);
 fs.unlinkSync(file);fs.symlinkSync('/dev/zero',file);assert.throws(()=>readSystemdKey(dir));
});
