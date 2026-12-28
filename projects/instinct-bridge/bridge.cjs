'use strict';
const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline/promises');
const {execFileSync} = require('node:child_process');
const {phoneJid,pn,waText,tgText,createRelay} = require('./relay.cjs');
const {createAllowlist,createAdmin}=require('./admin.cjs');
const {incoming,createRouting,requestCaption}=require('./number-routing.cjs');
const {forwardVoice,forwardTelegramVoice}=require('./voice.cjs');
const {createMessenger,isIdentity}=require('./messenger.cjs');
const {messengerPrompt,messengerMediaPrompt,forwardMessengerMedia}=require('./messenger-intake.cjs');
const {forwardWhatsAppMedia,forwardTelegramMedia}=require('./media.cjs');
const setup = process.argv.includes('--setup');
process.umask(0o077);
const error = (code) => console.error('[bridge]', code); // no credentials, IDs or message payloads
async function prompt(label) {
  if (!process.stdin.isTTY || !process.stdout.isTTY) throw Error('interactive-setup-required');
  // Disable terminal echo for authentication prompts and always restore it.
  const tty = require('node:fs').openSync('/dev/tty','r+');
  try {
    execFileSync('stty',['-echo'],{stdio:[tty,'ignore','ignore']});
    const rl = readline.createInterface({input:process.stdin,output:process.stdout,terminal:false});
    try {return await rl.question(label+' ');} finally {rl.close();process.stdout.write('\n');}
  } finally {
    execFileSync('stty',['echo'],{stdio:[tty,'ignore','ignore']});
    fs.closeSync(tty);
  }
}
async function main() {
  const owner = phoneJid(process.env.WA_OWNER_NUMBER || '');
  const bot = phoneJid(process.env.WA_BOT_NUMBER || '');
  if (owner === bot) throw Error('numbers-must-differ');
  const apiId=Number(process.env.TG_API_ID), apiHash=process.env.TG_API_HASH;
  if (!Number.isSafeInteger(apiId)||apiId<=0||!apiHash||!/^[0-9a-f]{32}$/i.test(apiHash)) throw Error('telegram-api-credentials-required');
  const dir=path.resolve(process.env.STATE_DIR || './state');
  fs.mkdirSync(dir, {recursive:true,mode:0o700});
  fs.chmodSync(dir,0o700);
  const sessionFile=path.join(dir,'telegram.session');
  const {TelegramClient,Api}=require('teleproto');
  const {StringSession}=require('teleproto/sessions');
  const {NewMessage}=require('teleproto/events');
  const {default:makeWASocket,useMultiFileAuthState,downloadMediaMessage}=await import('@whiskeysockets/baileys');
  if(typeof downloadMediaMessage!=='function'||typeof Api?.DocumentAttributeAudio!=='function')throw Error('voice-sdk-unavailable');
  const pino=require('pino');
  const session=new StringSession(fs.existsSync(sessionFile)?fs.readFileSync(sessionFile,'utf8').trim():'');
  const telegram=new TelegramClient(session,apiId,apiHash,{connectionRetries:5});
  telegram.setLogLevel('none');
  telegram.setParseMode(undefined);
  if(setup) {
    await telegram.start({
      phoneNumber:()=>prompt('Telegram phone with country code:'),
      phoneCode:()=>prompt('Telegram login code (enter privately here):'),
      password:()=>prompt('Telegram two-step password:'),
      onError:()=>error('telegram-login-error')
    });
    fs.writeFileSync(sessionFile, telegram.session.save(), {mode:0o600});
    fs.chmodSync(sessionFile,0o600);
  } else {
    await telegram.connect();
    if(!await telegram.checkAuthorization()) throw Error('telegram-setup-required');
  }
  const peer=await telegram.getEntity('instinct_telegram_bot');
  if(!peer?.bot||!peer.id) throw Error('instinct-peer-not-verified');
  const botId=String(peer.id);
  const authDir=path.join(dir,'whatsapp');
  const allowlist=createAllowlist({dir,owner,bot});
  const messenger=createMessenger({dir,onError:error});
  const routeAllowlist={has:id=>allowlist.has(id)||messenger.allowed(id)};
  const routing=createRouting({allowlist:routeAllowlist,dir});
  let socket, ready=false, started=0, stopping=false;
  let adminServer, healthTimer=null, credentialOk=null;
  const adminKey=path.join(__dirname,'admin-key.sha256');
  if(!setup&&fs.existsSync(adminKey)){
    adminServer=createAdmin({allowlist,owner,tokenHash:fs.readFileSync(adminKey,'utf8').trim(),status:()=>ready,messenger,enqueue:m=>relay.fromWhatsApp(m)});
    adminServer.on('error',()=>{error('admin-listener-failed');void stop(1)});
    adminServer.listen(18440,'127.0.0.1',()=>console.log('[bridge] admin ready'));
  }
  // Periodic read-only credential probe: a dead page token stays invisible until a send fails.
  async function checkMessengerCredential(){
    if(!messenger.status().configured)return;
    try{
      const health=await messenger.check();
      if(health.ok===credentialOk)return;
      credentialOk=health.ok;
      if(health.ok)console.log('[bridge] messenger-credential-ok');
      else{
        const detail=health.code!=null?'-code-'+health.code+(health.subcode!=null?'-'+health.subcode:''):'';
        error('messenger-credential-dead'+detail);
      }
    }catch{error('messenger-credential-check-failed');}
  }
  async function stop(status=0) {
    if(stopping)return;stopping=true;ready=false;
    if(healthTimer)clearInterval(healthTimer);
    try{adminServer?.close();}catch{}
    try{socket?.end(undefined);}catch{}
    try{await telegram.disconnect();}catch{}
    process.exit(status);
  }
  process.on('SIGTERM',()=>void stop());
  process.on('SIGINT',()=>void stop());
  const relay=createRelay({
    sendTelegram:async (text,message)=>{
      if(!ready)throw Error('not-ready');
      if(!routeAllowlist.has(message.sender||owner))throw Error('sender-removed');
      const tag=routing.begin(message.sender||owner);
      let sent;
      if(message.kind==='messenger-media'&&isIdentity(message.sender)){
        try{
          sent=await forwardMessengerMedia({media:message.media,peer,caption:requestCaption(tag,messengerMediaPrompt(message.text)),sendFile:(target,options)=>{if(!ready||!messenger.allowed(message.sender))throw Error('sender-removed');return telegram.sendFile(target,options)}});
          console.log('[bridge] messenger media forwarded');
        }catch(e){
          if(ready&&messenger.allowed(message.sender))await messenger.send(message.sender,e?.message==='media-size-unsupported'?'الملف أكبر من 32 ميجابايت. ابعت رابط بديل.':'تعذر نقل المرفق؛ ابعت الرابط أو الملف مرة أخرى.').catch(()=>{});
          throw e;
        }
      }else if(message.kind==='voice'){
        try{
          let voiceKind='voice';
          sent=await forwardVoice({
            message:message.media,peer,captionPrefix:requestCaption(tag),
            onKind:k=>{voiceKind=k},
            download:m=>downloadMediaMessage(m,'stream',{}, {logger:pino({level:'silent'}),reuploadRequest:socket.updateMediaMessage}),
            sendFile:(target,options)=>{if(!ready||!allowlist.has(message.sender))throw Error('sender-removed');return telegram.sendFile(target,options)},
            makeAudioAttribute:duration=>new Api.DocumentAttributeAudio({duration,voice:true})
          });
          console.log('[bridge] voice forwarded to telegram kind='+voiceKind);
        }catch(e){
          error('voice-delivery-uncertain');
          if(ready&&allowlist.has(message.sender)){
            const note=e?.message==='voice-too-large'?'الرسالة الصوتية أكبر من الحد المدعوم (16 ميجابايت أو 15 دقيقة).':'تعذر تأكيد إرسال الرسالة الصوتية. حاول تسجيل رسالة جديدة قصيرة.';
            await socket.sendMessage(message.sender,{text:note}).catch(()=>{});
          }
          throw e;
        }
      }else if(message.kind==='media'){
        try{
          let mediaKind='document';
          sent=await forwardWhatsAppMedia({
            message:message.media,peer,captionPrefix:requestCaption(tag),
            onKind:k=>{mediaKind=k},
            download:m=>downloadMediaMessage(m,'stream',{}, {logger:pino({level:'silent'}),reuploadRequest:socket.updateMediaMessage}),
            sendFile:(target,options)=>{if(!ready||!allowlist.has(message.sender))throw Error('sender-removed');return telegram.sendFile(target,options)}
          });
          console.log('[bridge] media forwarded to telegram kind='+mediaKind);
        }catch(e){
          error('media-delivery-uncertain');
          if(ready&&allowlist.has(message.sender))await socket.sendMessage(message.sender,{text:e?.message==='media-size-unsupported'?'الملف أكبر من الحد الحالي (32 ميجابايت).':'تعذر تأكيد إرسال المرفق. حاول إرساله مرة أخرى.'}).catch(()=>{});
          throw e;
        }
      }else sent=await telegram.sendMessage(peer,{message:requestCaption(tag,isIdentity(message.sender)?messengerPrompt(text):text),parseMode:undefined});
      routing.remember(tag,sent?.id);
    },
    sendWhatsApp:async (text,message)=>{
      if(!ready)throw Error('not-ready');
      const route=routing.resolveMessage(message);
      if(!route){console.log('[bridge] reply not forwarded: no reliable request correlation');return;}
      const target=route.sender;
      if(isIdentity(target)){
        if(message.kind==='media'||message.kind==='voice')await messenger.send(target,'وصل مرفق من Instinct. نقله إلى Messenger لسه غير مفعّل.');
        else if(route.text)await messenger.send(target,route.text);
        routing.remember(route.tag,message.id);return;
      }
      if(message.kind==='voice'){
        try{
          await forwardTelegramVoice({
            message:message.media,target,
            download:m=>telegram.downloadMedia(m,{}),
            send:(_target,content)=>{if(!ready||!allowlist.has(target))throw Error('sender-removed');return socket.sendMessage(target,content)}
          });
          console.log('[bridge] voice forwarded to whatsapp');
        }catch(e){
          error('voice-delivery-uncertain');
          if(ready&&allowlist.has(target))await socket.sendMessage(target,{text:e?.message==='voice-too-large'?'تعذر نقل الرسالة الصوتية: أكبر من 16 ميجابايت أو 15 دقيقة.':'تعذر تأكيد استلام الرسالة الصوتية من تيليجرام.'}).catch(()=>{});
          throw e;
        }
      }else if(message.kind==='media'){
        try{
          await forwardTelegramMedia({
            message:message.media, target,captionOverride:route.text,
            download:m=>telegram.downloadMedia(m,{}),
            send:(_target,content)=>{if(!ready||!allowlist.has(target))throw Error('sender-removed');return socket.sendMessage(target,content)}
          });
          console.log('[bridge] media forwarded to whatsapp');
        }catch(e){
          error('media-delivery-uncertain');
          if(ready&&allowlist.has(target))await socket.sendMessage(target,{text:e?.message==='media-size-unsupported'?'تعذر نقل المرفق: أكبر من 32 ميجابايت أو حجمه غير معروف.':'تعذر تأكيد استلام المرفق من تيليجرام.'}).catch(()=>{});
          throw e;
        }
      }else if(route.text&&allowlist.has(target))await socket.sendMessage(target,{text:route.text});
      routing.remember(route.tag,message.id);
    },
    onError:error
  });
  telegram.addEventHandler(event=>{
    if(ready&&!setup)void relay.fromTelegram(tgText(event,botId,started));
  },new NewMessage({incoming:true}));
  async function connectWA() {
    const {state,saveCreds}=await useMultiFileAuthState(authDir);
    if(!setup&&!state.creds.registered)throw Error('whatsapp-setup-required');
    let requested=false, saves=Promise.resolve();
    const s=makeWASocket({auth:state,logger:pino({level:'silent'}),syncFullHistory:false,shouldSyncHistoryMessage:()=>false,markOnlineOnConnect:false,printQRInTerminal:false});
    socket=s;
    s.ev.on('creds.update',()=>{saves=saves.then(()=>saveCreds()).catch(()=>{error('session-save-failed');void stop(1);});});
    s.ev.on('messages.upsert',event=>{
      if(s!==socket||!ready||setup||event.type!=='notify') return;
      for(const m of event.messages||[])void relay.fromWhatsApp(incoming(m,allowlist,started));
    });
    s.ev.on('connection.update',async ({connection,qr,lastDisconnect})=>{
      if(s!==socket||stopping)return;
      try {
        if(qr&&setup&&!state.creds.registered&&!requested){
          requested=true;
          if(!process.stdout.isTTY)throw Error('private-terminal-required');
          const code=await s.requestPairingCode(process.env.WA_BOT_NUMBER);
          // Only interactive setup prints the linking code; never run setup in CI or journald.
          console.log('WhatsApp bot account: Linked Devices > Link a Device > Link with phone number:',code);
        }
        if(connection==='open'){
          if((pn(s.user?.id)||pn(s.user?.phoneNumber))!==bot){error('wrong-whatsapp-account');await stop(1);return;}
          await saves;
          if(setup){console.log('Both accounts authenticated. Setup complete; start separately.');await stop();return;}
          started=Math.floor(Date.now()/1000);
          ready=true;
          console.log('[bridge] ready');
        }
        if(connection==='close'){
          ready=false;
          await saves;
          if(stopping)return;
          const status=lastDisconnect?.error?.output?.statusCode;
          if(setup&&status===515){await connectWA();return;}
          error('whatsapp-disconnected');
          await stop(1);
        }
      }catch{error('whatsapp-connection-failed');await stop(1);}
    });
  }
  if(messenger.status().configured){
    void checkMessengerCredential();
    healthTimer=setInterval(()=>void checkMessengerCredential(),15*60*1000);
    healthTimer.unref?.();
  }
  await connectWA();
}
main().catch(()=>{error('startup-failed; check private settings and setup');process.exit(1);});
