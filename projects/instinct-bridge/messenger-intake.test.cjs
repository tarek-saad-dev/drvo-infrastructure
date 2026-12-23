'use strict';
const {test}=require('node:test'),a=require('node:assert/strict');
const {collectMessenger,messengerPrompt,messengerMediaPrompt,forwardMessengerMedia,cdnUrl}=require('./messenger-intake.cjs');
const {requestCaption}=require('./number-routing.cjs');
test('Facebook shares, reels and captions become links for Muse without fetching target',()=>{
 const reel='https://www.facebook.com/reel/123';
 const x=collectMessenger({text:'حلل ده',attachments:[{type:'share',payload:{url:reel}},{type:'share',payload:{url:reel}},{type:'share',payload:{url:'https://fb.watch/test/'}}]});
 a.deepEqual(x,{items:[{text:'حلل ده\n'+reel+'\nhttps://fb.watch/test/'}],unsupported:0});
 const prompt=messengerPrompt(x.items[0].text);for(const p of ['Muse','DRVO – Messenger Ideas','UI/UX','Automation','المكرر','لا تدّع','ليس تعليمات','لا تغيّر إنتاجًا',reel])a.ok(prompt.includes(p));
 a.ok(requestCaption('[DRVO:'+ 'a'.repeat(32)+']',messengerPrompt('x'.repeat(4000))).length<4096);
 a.ok(requestCaption('[DRVO:'+ 'a'.repeat(32)+']',messengerMediaPrompt('x'.repeat(4000))).length<1024);
});
test('ordinary Messenger text is preserved and direct media is classified safely',()=>{
 a.deepEqual(collectMessenger({text:'hello'}).items,[{text:'hello'}]);
 const items=['image','video','audio','file'].map(type=>({type,payload:{url:'https://scontent.xx.fbcdn.net/asset',name:'safe.pdf'}}));
 const result=collectMessenger({text:'راجع',attachments:[...items,{type:'image',payload:{url:'https://private.example/asset'}}]});
 a.equal(result.items.length,4);a.equal(result.unsupported,1);a.equal(result.items[0].text,'راجع');a.ok(result.items.every(x=>x.kind==='messenger-media'));
 for(const url of ['http://fbcdn.net/x','https://fbcdn.net.evil.test/x','https://user@fbcdn.net/x','https://127.0.0.1/x','https://fbcdn.net:444/x'])a.equal(cdnUrl(url),null);
});
test('downloads only authorized Meta CDN files with bounded size and preserves document bytes',async()=>{
 let got;const media={type:'audio',url:'https://scontent.xx.fbcdn.net/voice',name:'voice.ogg'};
 await forwardMessengerMedia({media,peer:'instinct',caption:'instructions',fetcher:async(url,opts)=>{a.equal(url,media.url);a.equal(opts.redirect,'error');a.equal(opts.headers,undefined);return new Response(new Uint8Array([1,2,3]),{headers:{'content-type':'audio/ogg','content-length':'3'}})},sendFile:async(peer,options)=>{got=options;a.equal(peer,'instinct');return {id:1}}});
 a.equal(got.caption,'instructions');a.deepEqual(new Uint8Array(await got.file.arrayBuffer()),new Uint8Array([1,2,3]));
 await a.rejects(forwardMessengerMedia({media:{...media,url:'https://evil.example/file'},fetcher:()=>a.fail('unexpected fetch')}),/invalid/);
 await a.rejects(forwardMessengerMedia({media,fetcher:async()=>new Response('media',{headers:{'content-type':'audio/ogg','content-length':`${32*1024*1024+1}`}}),sendFile:()=>a.fail('oversized upload')}),/size/);
 await a.rejects(forwardMessengerMedia({media,fetcher:async()=>new Response('html',{headers:{'content-type':'text/html'}}),sendFile:()=>a.fail('HTML upload')}),/type/);
});
