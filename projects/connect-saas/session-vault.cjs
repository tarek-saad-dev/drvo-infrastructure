'use strict';
// Per-tenant encrypted session records. The key is supplied by a separate
// operator-managed credential store, never persisted inside the session directory.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {DatabaseSync}=require('node:sqlite');
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(x);
function openSessionVault({dir,tenantId,key,create=false}){
 if(!uuid(tenantId)||!Buffer.isBuffer(key)||key.length!==32||!path.isAbsolute(dir))throw Error('invalid-vault');
 const st=fs.lstatSync(dir);
 if(!st.isDirectory()||(st.mode&0o077)||st.uid!==process.getuid())throw Error('unsafe-vault-directory');
 const filename=path.join(dir,'session.sqlite');
 if(create){const fd=fs.openSync(filename,'wx',0o600);fs.closeSync(fd)}
 const s=fs.lstatSync(filename);
 if(!s.isFile()||(s.mode&0o077)||s.uid!==process.getuid())throw Error('unsafe-vault-file');
 const secret=Buffer.from(key),old=process.umask(0o077);let db;
 try{db=new DatabaseSync(filename);db.exec('PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL; PRAGMA busy_timeout=1000; PRAGMA secure_delete=ON; CREATE TABLE IF NOT EXISTS record (name TEXT PRIMARY KEY, ciphertext BLOB NOT NULL)');}
 catch(e){db?.close();secret.fill(0);throw e}finally{process.umask(old)}
 const valid=x=>typeof x==='string'&&x.length>0&&x.length<=1024;
 const hash=name=>crypto.createHmac('sha256',secret).update(JSON.stringify([tenantId,name])).digest('hex');
 const aad=name=>Buffer.from(JSON.stringify(['drvo-vault-v1',tenantId,name]));
 function protect(name,data){
  if(!valid(name)||typeof data!=='string'||Buffer.byteLength(data)>4*1024*1024)throw Error('invalid-vault-record');
  const iv=crypto.randomBytes(12),cipher=crypto.createCipheriv('aes-256-gcm',secret,iv);
  cipher.setAAD(aad(name));return Buffer.concat([iv,cipher.update(data,'utf8'),cipher.final(),cipher.getAuthTag()]);
 }
 function read(name){
  if(!valid(name))throw Error('invalid-vault-record');
  const row=db.prepare('SELECT ciphertext FROM record WHERE name=?').get(hash(name));if(!row)return null;
  const b=Buffer.from(row.ciphertext);if(b.length<28||b.length>4*1024*1024+28)throw Error('invalid-vault-record');
  try{const d=crypto.createDecipheriv('aes-256-gcm',secret,b.subarray(0,12));d.setAAD(aad(name));d.setAuthTag(b.subarray(-16));return Buffer.concat([d.update(b.subarray(12,-16)),d.final()]).toString('utf8')}catch{throw Error('vault-authentication-failed')}
 }
 function batch(entries){
  if(!Array.isArray(entries)||entries.length>2000)throw Error('invalid-vault-batch');
  db.exec('BEGIN IMMEDIATE');
  try{for(const [name,value] of entries){if(!valid(name))throw Error('invalid-vault-record');if(value===null)db.prepare('DELETE FROM record WHERE name=?').run(hash(name));else db.prepare('INSERT INTO record VALUES(?,?) ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext').run(hash(name),protect(name,value))}
   db.exec('COMMIT');
  }catch(e){db.exec('ROLLBACK');throw e}
 }
 let closed=false;
 function close(){if(!closed){closed=true;try{db.close()}finally{secret.fill(0)}}}
 try{if(create)batch([['vault-check','drvo-vault-v1']]);else if(read('vault-check')!=='drvo-vault-v1')throw Error('vault-authentication-failed')}
 catch(e){close();throw e}
 return {read,batch,write(name,value){batch([[name,value]])},close};
}
// Equivalent Baileys AuthenticationState interface, without its plaintext
// multi-file backend. Preserve BufferJSON and app-state protobuf conversion.
function encryptedAuthState(vault,sdk,{create=false}={}){
 const {BufferJSON,initAuthCreds,proto}=sdk;
 if(!BufferJSON?.replacer||!BufferJSON?.reviver||!initAuthCreds||!proto?.Message?.AppStateSyncKeyData?.fromObject)throw Error('sdk-auth-interface-required');
 const decode=x=>JSON.parse(x,BufferJSON.reviver),encode=x=>JSON.stringify(x,BufferJSON.replacer);
 const stored=vault.read('wa:creds');
 if(stored===null&&!create)throw Error('whatsapp-setup-required');
 const creds=stored===null?initAuthCreds():decode(stored);
 if(stored===null)vault.write('wa:creds',encode(creds));
 const name=(type,id)=>'wa:key:'+JSON.stringify([type,id]);
 return {state:{creds,keys:{
  async get(type,ids){const data=Object.create(null);for(const id of ids){const v=vault.read(name(type,id));if(v!==null){let x=decode(v);if(type==='app-state-sync-key')x=proto.Message.AppStateSyncKeyData.fromObject(x);data[id]=x}}return data},
  async set(data){const batch=[];for(const [type,items] of Object.entries(data))for(const [id,value] of Object.entries(items))batch.push([name(type,id),value==null?null:encode(value)]);vault.batch(batch)}
 }},async saveCreds(){vault.write('wa:creds',encode(creds))}};
}
module.exports={openSessionVault,encryptedAuthState};
