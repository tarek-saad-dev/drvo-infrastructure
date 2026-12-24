'use strict';
// Internal control loop; provider permissions are checked by operator-owned configuration.
function createPilotRuntime({db,providerAuthorized=()=>false,open,maxActive=3,checkIntervalMs=1000}){
 const workers=new Map();
 let timer=null;
 function recheck(){
  for(const id of workers.keys()){
   let valid=false;try{valid=providerAuthorized(id)&&db.pilotState(id)?.consented}catch{}
   if(!valid)void stop(id).catch(()=>{});
  }
  if(!workers.size&&timer){clearInterval(timer);timer=null}
 }
 function status(id){return workers.get(id)?.phase||'stopped'}
 async function start(id){
  if(!providerAuthorized(id)||!db.pilotState(id)?.consented)throw Error('pilot-not-authorized');
  if(workers.has(id)||workers.size>=maxActive)throw Error('pilot-busy');
  const entry={phase:'starting',worker:null};workers.set(id,entry);if(!timer){timer=setInterval(recheck,checkIntervalMs);timer.unref()}
  function disconnected(){if(workers.get(id)===entry){entry.phase='stopped';if(!entry.stopping)workers.delete(id)}}
  entry.ready=Promise.resolve().then(()=>open(id,disconnected));
  try{
   const worker=await entry.ready;entry.worker=worker;
   if(entry.stopping||!providerAuthorized(id)||!db.pilotState(id)?.consented){
    if(!entry.stopping)await stop(id);
    return;
   }
   // An early disconnect must not re-add a completed worker.
   if(workers.get(id)===entry)entry.phase='connected';
   else await worker.close();
  }catch{if(workers.get(id)===entry&&!entry.stopping)workers.delete(id);throw Error('pilot-start-failed')}
 }
 function stop(id){
  const entry=workers.get(id);if(!entry)return Promise.resolve();
  if(entry.stopping)return entry.stopping;
  entry.phase='stopping';entry.stopping=entry.ready.then(worker=>worker.close(),()=>{}).then(()=>{if(workers.get(id)===entry)workers.delete(id)},()=>{entry.phase='error';throw Error('pilot-stop-failed')});
  return entry.stopping;
 }
 return {status,start,stop,recheck,async close(){if(timer){clearInterval(timer);timer=null}await Promise.all([...workers.keys()].map(stop))}};
}
module.exports={createPilotRuntime};
