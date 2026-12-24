'use strict';
// Offline compatibility acceptance against the pinned installed SDK. No socket.
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const {existingSdk}=require('./paired-workspace.cjs');
const {openSessionVault,encryptedAuthState}=require('./session-vault.cjs');
(async()=>{
 const sdk=await existingSdk(),dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-sdk-'));
 const config={dir,tenantId:crypto.randomUUID(),key:crypto.randomBytes(32)};
 let vault;
 try{
  vault=openSessionVault({...config,create:true});const a=encryptedAuthState(vault,sdk,{create:true});
  await a.state.keys.set({session:{test:Buffer.from([1,2,3])}});await a.saveCreds();
  vault.close();vault=openSessionVault(config);const b=encryptedAuthState(vault,sdk);
  assert.deepEqual(Buffer.from((await b.state.keys.get('session',['test'])).test),Buffer.from([1,2,3]));
  assert.ok(b.state.creds);console.log('CONNECT_PINNED_SDK_VAULT_OFFLINE_VERIFIED');
 }finally{vault?.close();config.key.fill(0);fs.rmSync(dir,{recursive:true,force:true})}
})().catch(()=>{console.error('CONNECT_PINNED_SDK_VAULT_OFFLINE_FAILED');process.exitCode=1});
