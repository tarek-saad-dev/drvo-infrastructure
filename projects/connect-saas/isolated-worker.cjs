'use strict';
// Single-tenant runtime entry for a restricted worker identity. A trusted
// provisioner must create the private state and control boundary first.
const {workerControl}=require('./worker-boundary.cjs');
const {createRegistry}=require('./relay.cjs');
const {openPairedWorkspace}=require('./paired-workspace.cjs');
async function startIsolatedWorker({tenantId,controlDir,stateRoot,routingDir,workerGid,controllerUid=0,loadSdk,onClosed=()=>{}}){
 const db=workerControl({tenantId,dir:controlDir,workerGid,controllerUid});
 if(!db.authorized(tenantId))throw Error('worker-not-authorized');
 const registry=createRegistry({db,dir:routingDir,maxTenants:1,requireConsent:true});
 let timer,worker,closed=false,closing;
 function ended(){closed=true;clearInterval(timer);onClosed()}
 worker=await openPairedWorkspace({db,registry,stateRoot,tenantId,approvedUse:true,providerAuthorized:db.authorized,loadSdk,onClosed:ended});
 function close(){if(!closing)closing=worker.close().finally(()=>clearInterval(timer));return closing}
 if(closed||!db.authorized(tenantId)){await close();throw Error('worker-not-authorized')}
 timer=setInterval(()=>{if(!db.authorized(tenantId))void close().catch(()=>{})},500);timer.unref();
 return {close};
}
module.exports={startIsolatedWorker};
