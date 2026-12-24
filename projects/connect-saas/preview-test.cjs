'use strict';
// A local test of the actual routing implementation. No provider SDKs or external requests.
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {createRegistry}=require('./relay.cjs');
async function testRoute({db,tenantId}){
 const config=db.view(tenantId);
 if(!config.bot||!config.owner)throw Error('numbers-required');
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'drvo-connect-route-test-'));
 let adapter;
 try{
  // Freeze this account's settings for this short simulation. No provider identity is asserted.
  const registry=createRegistry({db:{view(id){if(id!==tenantId)throw Error('wrong-tenant');return config}},dir,maxTenants:1});
  let requests=0,reply;
  const deliveries=[];
  adapter=registry.register({tenantId,telegramAccountId:'1',telegramPeerId:'2',whatsappNumber:config.bot,
   sendTelegram:async text=>{requests++;reply=text;return {id:requests}},
   sendWhatsApp:async (target,text)=>{deliveries.push({target,text})}
  });
  const all=[config.owner,...config.senders];
  const date=Math.floor(Date.now()/1000)+1;
  for(let i=0;i<all.length;i++){
   const sender=all[i],id=i+1,content='DRVO test '+id;
   const status=await adapter.fromWhatsApp({key:{id:'test'+id,remoteJid:sender+'@s.whatsapp.net',fromMe:false},messageTimestamp:date,message:{conversation:content}});
   if(status!=='sent'||!reply.includes(content))throw Error('forward-test-failed');
   const answer='DRVO demo response '+id;
   await adapter.fromTelegram({isPrivate:true,message:{id:100+id,date,senderId:'2',chatId:'2',replyTo:{replyToMsgId:id},message:answer}});
   if(deliveries.length!==id||deliveries[i].target!==sender+'@s.whatsapp.net'||deliveries[i].text!==answer)throw Error('reply-test-failed');
  }
  // A reply without a correlation must never be sent.
  await adapter.fromTelegram({isPrivate:true,message:{id:999,date,senderId:'2',chatId:'2',message:'Uncorrelated test'}});
  if(deliveries.length!==all.length)throw Error('unexpected-delivery');
  return {count:all.length};
 }finally{try{await adapter?.close()}finally{fs.rmSync(dir,{recursive:true,force:true})}}
}
module.exports={testRoute};
