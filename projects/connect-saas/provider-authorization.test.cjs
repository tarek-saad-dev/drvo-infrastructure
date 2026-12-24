'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto');
const {createProviderAuthorization}=require('./provider-authorization.cjs');
test('only a valid, current, unrevoked, two-provider operator approval authorizes the exact tenant',t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-connect-approval-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
 const filename=path.join(dir,'approvals.json'),tenantId=crypto.randomUUID(),other=crypto.randomUUID();let now=100000;
 const gate=createProviderAuthorization({filename,ownerUid:process.getuid(),clock:()=>now});
 const approval={tenantId,scope:'private-telegram-whatsapp-text-pilot',revoked:false,instinctEvidence:'approval-instinct-test',whatsappEvidence:'approval-whatsapp-test',notBefore:now,expires:now+1000};
 const write=rows=>fs.writeFileSync(filename,JSON.stringify({version:1,approvals:rows}),{mode:0o600});
 assert.equal(gate(tenantId),false);write([{...approval,whatsappEvidence:''}]);assert.equal(gate(tenantId),false);
 write([approval]);assert.equal(gate(tenantId),true);assert.equal(gate(other),false);assert.equal(gate('../bad'),false);
 write([approval,approval]);assert.equal(gate(tenantId),false);write([{...approval,revoked:true}]);assert.equal(gate(tenantId),false);
 write([approval]);now+=1000;assert.equal(gate(tenantId),false);now-=1000;
 fs.chmodSync(filename,0o666);assert.equal(gate(tenantId),false);fs.chmodSync(filename,0o600);
 const moved=filename+'.old';fs.renameSync(filename,moved);fs.symlinkSync(moved,filename);assert.equal(gate(tenantId),false);
});
