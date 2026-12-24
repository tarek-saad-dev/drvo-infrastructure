'use strict';
// Operator-owned approval manifest; never accepts provider approval from a browser.
// Neither provider SDK nor the public simulation service uses this module by default.
const fs=require('node:fs'),path=require('node:path');
const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(x);
const evidence=x=>typeof x==='string'&&/^[A-Za-z0-9._:/-]{1,160}$/.test(x);
function createProviderAuthorization({filename,ownerUid=0,clock=Date.now}){
 if(!path.isAbsolute(filename)||!Number.isSafeInteger(ownerUid)||ownerUid<0)throw Error('invalid-approval-location');
 return tenantId=>{
  if(!uuid(tenantId))return false;
  let fd;
  try{
   // In production the manifest directory and file are owned by the trusted operator;
   // reject symlinks, writable parent directories, file substitution, and oversized content.
   const dir=fs.lstatSync(path.dirname(filename));
   if(!dir.isDirectory()||dir.uid!==ownerUid||(dir.mode&0o022))return false;
   fd=fs.openSync(filename,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);
   const st=fs.fstatSync(fd);
   if(!st.isFile()||st.uid!==ownerUid||(st.mode&0o022)||st.size>32768)return false;
   const data=JSON.parse(fs.readFileSync(fd,'utf8'));
   if(data.version!==1||!Array.isArray(data.approvals)||data.approvals.length>20)return false;
   const rows=data.approvals.filter(x=>x?.tenantId===tenantId);
   if(rows.length!==1)return false;
   const row=rows[0],now=clock();
   return row.scope==='private-telegram-whatsapp-text-pilot'&&row.revoked===false&&
    evidence(row.instinctEvidence)&&evidence(row.whatsappEvidence)&&
    Number.isSafeInteger(row.notBefore)&&Number.isSafeInteger(row.expires)&&row.notBefore<=now&&now<row.expires&&
    row.expires-row.notBefore<=30*86400000;
  }catch{return false}finally{if(fd!==undefined)fs.closeSync(fd)}
 };
}
module.exports={createProviderAuthorization};
