'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os'),crypto=require('node:crypto');
const {DatabaseSync}=require('node:sqlite');
const {openSessionVault,encryptedAuthState}=require('./session-vault.cjs');
function fixture(t){const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-vault-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));return{dir,tenantId:crypto.randomUUID(),key:crypto.randomBytes(32)}}
const sdk={BufferJSON:{replacer:(_k,v)=>v,reviver:(_k,v)=>v?.type==='Buffer'?Buffer.from(v.data):v},initAuthCreds:()=>({registered:false,secret:Buffer.from('synthetic-secret')}),proto:{Message:{AppStateSyncKeyData:{fromObject:x=>({...x,converted:true})}}}};
test('encrypted storage survives restart without plaintext and rejects another tenant or key',t=>{
 const cfg=fixture(t),v=openSessionVault({...cfg,create:true});v.write('telegram.session','SYNTHETIC-TG-SESSION');v.close();
 const raw=fs.readFileSync(path.join(cfg.dir,'session.sqlite'));assert.equal(raw.includes('SYNTHETIC-TG-SESSION'),false);assert.equal(raw.includes('telegram.session'),false);
 assert.throws(()=>openSessionVault({...cfg,key:crypto.randomBytes(32)}),/vault-authentication-failed/);
 assert.throws(()=>openSessionVault({...cfg,tenantId:crypto.randomUUID()}),/vault-authentication-failed/);
 assert.throws(()=>openSessionVault({...cfg,create:true}),/EEXIST/);
 const reopened=openSessionVault(cfg);assert.equal(reopened.read('telegram.session'),'SYNTHETIC-TG-SESSION');reopened.close();
});
test('encrypted Baileys auth interface persists creds, binary keys, deletion and atomic batches',async t=>{
 const cfg=fixture(t),v=openSessionVault({...cfg,create:true});
 assert.throws(()=>encryptedAuthState(v,sdk),/whatsapp-setup-required/);
 const a=encryptedAuthState(v,sdk,{create:true});a.state.creds.registered=true;await a.saveCreds();
 await a.state.keys.set({'session':{one:Buffer.from('sensitive-key')},'app-state-sync-key':{two:{key:Buffer.from('app-state')}}});
 assert.throws(()=>v.batch([['partial','should not persist'],['','bad']]),/invalid-vault-record/);assert.equal(v.read('partial'),null);
 v.close();const r=openSessionVault(cfg),b=encryptedAuthState(r,sdk);
 assert.equal(b.state.creds.registered,true);assert.deepEqual((await b.state.keys.get('session',['one'])).one,Buffer.from('sensitive-key'));
 assert.equal((await b.state.keys.get('app-state-sync-key',['two'])).two.converted,true);
 await b.state.keys.set({session:{one:null}});assert.equal((await b.state.keys.get('session',['one'])).one,undefined);r.close();
 assert.equal(fs.readFileSync(path.join(cfg.dir,'session.sqlite')).includes('sensitive-key'),false);
});
test('authenticated encryption rejects tampered ciphertext',t=>{
 const cfg=fixture(t),v=openSessionVault({...cfg,create:true});v.write('secret','text');v.close();
 const db=new DatabaseSync(path.join(cfg.dir,'session.sqlite'));db.exec("UPDATE record SET ciphertext=zeroblob(length(ciphertext))");db.close();
 assert.throws(()=>openSessionVault(cfg),/vault-authentication-failed/);
});
