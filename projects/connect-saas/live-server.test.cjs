'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const { EventEmitter } = require('node:events');
const { Readable } = require('node:stream');
const { createLiveConnectServer } = require('./live-server.cjs');
const { createPilotRuntime } = require('./pilot-runtime.cjs');
const { createKeyRing, hasPairedSession, unlinkWorkspace } = require('./workspace-lifecycle.cjs');
const { createPortal } = require('../instinct-bridge/setup/portal.cjs');

const PASSWORD = 'test-only-password-47';
const ORIGIN = 'https://connect.drvotech.test';

function createMockSdkHarness() {
  const codec = {
    BufferJSON: {
      replacer: (_k, v) => v,
      reviver: (_k, v) => (v?.type === 'Buffer' ? Buffer.from(v.data) : v)
    },
    initAuthCreds: () => ({ registered: false }),
    proto: { Message: { AppStateSyncKeyData: { fromObject: x => x } } }
  };

  const accountsByTgPhone = new Map();
  const accountsBySession = new Map();
  const activeSockets = new Map();
  const tgHandlers = new Map();
  const sentToTg = new Map();
  const sentFilesToTg = new Map();
  const sentToWa = new Map();
  const oggPayload = Buffer.concat([Buffer.from('OggS'), Buffer.alloc(24, 1), Buffer.from('OpusHead'), Buffer.alloc(16, 2)]);

  function registerAccount({ tgPhone, tgId, bot, session }) {
    accountsByTgPhone.set(tgPhone, { tgPhone, tgId, bot, session });
    accountsBySession.set(session, { tgPhone, tgId, bot, session });
    sentToTg.set(tgId, []);
    sentFilesToTg.set(tgId, []);
    sentToWa.set(bot, []);
  }

  class StringSession {
    constructor(value) {
      this.value = value || '';
    }
    save() {
      return this.value;
    }
  }

  class TelegramClient {
    constructor(session) {
      this._session = session;
      this._account = accountsBySession.get(session.value) || null;
    }
    setLogLevel() {}
    setParseMode() {}
    async connect() {}
    async checkAuthorization() {
      return Boolean(this._account);
    }
    async start({ phoneNumber, phoneCode }) {
      const phone = (await phoneNumber()).replace(/^\+/, '');
      const code = await phoneCode();
      if (code !== '12345') throw Error('PHONE_CODE_INVALID');
      const acc = accountsByTgPhone.get(phone);
      if (!acc) throw Error('PHONE_NUMBER_INVALID');
      this._account = acc;
      this._session.value = acc.session;
    }
    get session() {
      return this._session;
    }
    async getMe() {
      return { id: this._account.tgId, phone: this._account.tgPhone, bot: false };
    }
    async getEntity(peer) {
      assert.equal(peer, 'instinct_telegram_bot');
      return { id: '900', bot: true };
    }
    addEventHandler(handler) {
      const id = this._account.tgId;
      if (!tgHandlers.has(id)) tgHandlers.set(id, new Set());
      tgHandlers.get(id).add(handler);
    }
    removeEventHandler(handler) {
      tgHandlers.get(this._account?.tgId)?.delete(handler);
    }
    async sendMessage(_peer, payload) {
      const list = sentToTg.get(this._account.tgId);
      list.push(payload.message);
      return { id: 500 + list.length };
    }
    async sendFile(_peer, options) {
      const list = sentFilesToTg.get(this._account.tgId);
      list.push(options);
      return { id: 600 + list.length };
    }
    async downloadMedia() {
      return Buffer.from('mock-telegram-photo-bytes');
    }
    async disconnect() {}
  }

  class DocumentAttributeAudio {
    constructor(opts) {
      Object.assign(this, opts);
    }
  }

  const loadSdk = async () => ({
    ...codec,
    TelegramClient,
    Api: { DocumentAttributeAudio },
    StringSession,
    NewMessage: class {},
    pino: () => ({}),
    downloadMediaMessage: async msg => Readable.from([msg?.message?.audioMessage ? oggPayload : Buffer.from('mock-wa-image-bytes')]),
    useMultiFileAuthState: () => {
      throw Error('plaintext-fallback-forbidden');
    },
    makeWASocket: ({ auth }) => {
      const ev = new EventEmitter();
      let botNumber = auth.creds.botNumber || null;
      const socket = {
        ev,
        get user() {
          return botNumber ? { id: botNumber + '@s.whatsapp.net' } : undefined;
        },
        async requestPairingCode(num) {
          botNumber = num;
          auth.creds.registered = true;
          auth.creds.botNumber = num;
          setImmediate(() => {
            ev.emit('creds.update');
            ev.emit('connection.update', { connection: 'open' });
          });
          return 'PAIR-1234';
        },
        async sendMessage(target, content) {
          sentToWa.get(botNumber).push({ target, ...content });
        },
        end() {
          if (activeSockets.get(botNumber) === socket) activeSockets.delete(botNumber);
        }
      };
      if (auth.creds.registered) {
        activeSockets.set(botNumber, socket);
        setImmediate(() => ev.emit('connection.update', { connection: 'open' }));
      } else {
        setImmediate(() => ev.emit('connection.update', { qr: 'mock-qr' }));
      }
      return socket;
    }
  });

  return { registerAccount, loadSdk, activeSockets, tgHandlers, sentToTg, sentFilesToTg, sentToWa };
}

test('keyring derives isolated 32-byte keys per tenant and blocks use after close', () => {
  const master = crypto.randomBytes(32);
  const ring = createKeyRing({ masterKey: master });
  const a = crypto.randomUUID();
  const b = crypto.randomUUID();
  const ka1 = ring.forTenant(a);
  const ka2 = ring.forTenant(a);
  const kb = ring.forTenant(b);
  assert.equal(ka1.length, 32);
  assert.deepEqual(ka1, ka2);
  assert.notDeepEqual(ka1, kb);
  ring.close();
  assert.throws(() => ring.forTenant(a), /keyring-closed/);
});

test('full multi-tenant live flow: invite, encrypted pairing, dual routing, unlink and re-pair', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'drvo-live-test-'));
  const controlDir = path.join(root, 'control');
  const stateRoot = path.join(root, 'state');
  const routingDir = path.join(root, 'routing');
  const masterKey = crypto.randomBytes(32);
  const approved = new Set();
  const harness = createMockSdkHarness();

  harness.registerAccount({ tgPhone: '201000000101', tgId: '1001', bot: '201000000001', session: 'tg-session-drvo' });
  harness.registerAccount({ tgPhone: '201000000202', tgId: '2002', bot: '201000000003', session: 'tg-session-cut' });

  const live = createLiveConnectServer({
    controlDir,
    stateRoot,
    routingDir,
    origin: ORIGIN,
    secure: true,
    masterKey,
    providerAuthorized: id => approved.has(id),
    loadSdk: harness.loadSdk,
    portalFactory: createPortal
  });
  await new Promise(resolve => live.server.listen(0, '127.0.0.1', resolve));
  t.after(async () => {
    await live.close();
    fs.rmSync(root, { recursive: true, force: true });
  });

  const base = 'http://127.0.0.1:' + live.server.address().port;

  async function postForm(urlPath, body, cookie) {
    return fetch(base + urlPath, {
      method: 'POST',
      redirect: 'manual',
      headers: {
        origin: ORIGIN,
        'content-type': 'application/x-www-form-urlencoded',
        ...(cookie ? { cookie } : {})
      },
      body: new URLSearchParams(body)
    });
  }

  async function onboardAndPair({ login, label, bot, owner, extra, tgPhone }) {
    const invite = live.db.invite();
    const reg = await postForm('/register', { invite, login, label, password: PASSWORD });
    assert.equal(reg.status, 303);
    const cookie = reg.headers.get('set-cookie').split(';')[0];
    const tenantId = live.db.auth(cookie.split('=')[1]).tenant_id;
    approved.add(tenantId);

    const getDash = async () => (await fetch(base + '/', { headers: { cookie } })).text();
    let html = await getDash();
    const csrf = html.match(/name="csrf" value="([a-f0-9]{64})"/)[1];

    assert.equal((await postForm('/numbers', { csrf, bot, owner }, cookie)).status, 303);
    if (extra) assert.equal((await postForm('/add', { csrf, number: extra }, cookie)).status, 303);
    assert.equal((await postForm('/consent', { csrf, accept: 'yes' }, cookie)).status, 303);

    // Cannot start before pairing
    const earlyStart = await postForm('/start', { csrf }, cookie);
    assert.equal(earlyStart.status, 400);
    assert.match(await earlyStart.text(), /اربط حساب تيليجرام وواتساب أولًا/);

    // Launch scoped pairing wizard
    const pairRes = await postForm('/pair', { csrf }, cookie);
    assert.equal(pairRes.status, 303);
    const [pairPath, secret] = pairRes.headers.get('location').split('#');
    assert.match(pairPath, /^\/_pair_[a-f0-9]{32}\/$/);

    const pLogin = await postForm(pairPath + 'login', { token: secret }, cookie);
    assert.equal(pLogin.status, 303);
    const portalCookie = cookie + '; ' + pLogin.headers.get('set-cookie').split(';')[0];

    const configHtml = await (await fetch(base + pairPath, { headers: { cookie: portalCookie } })).text();
    const pCsrf = configHtml.match(/name="csrf" value="([a-f0-9]{64})"/)[1];
    const cfgRes = await postForm(pairPath + 'config', {
      csrf: pCsrf,
      owner,
      bot,
      telegram: tgPhone,
      apiId: '12345',
      apiHash: 'a'.repeat(32)
    }, portalCookie);
    assert.equal(cfgRes.status, 303);

    // Wait for telegram-code stage and submit code
    for (let i = 0; i < 20; i++) {
      const stageHtml = await (await fetch(base + pairPath, { headers: { cookie: portalCookie } })).text();
      if (stageHtml.includes('كود تيليجرام')) break;
      await new Promise(r => setTimeout(r, 10));
    }
    const codeRes = await postForm(pairPath + 'step', { csrf: pCsrf, value: '12345' }, portalCookie);
    assert.equal(codeRes.status, 303);

    // Wait for completion
    let completed = false;
    for (let i = 0; i < 30; i++) {
      const stageHtml = await (await fetch(base + pairPath, { headers: { cookie: portalCookie } })).text();
      if (stageHtml.includes('تم تسجيل الدخول للحسابين')) {
        completed = true;
        break;
      }
      await new Promise(r => setTimeout(r, 15));
    }
    assert.equal(completed, true);

    // Verify encrypted vault exists and contains no plaintext session
    const vaultFile = path.join(stateRoot, tenantId, 'session.sqlite');
    assert.equal(fs.existsSync(vaultFile), true);
    assert.equal(fs.readFileSync(vaultFile).includes('tg-session'), false);
    assert.equal(hasPairedSession({ stateRoot, tenantId }), true);

    // Dashboard now shows start + unlink buttons, and rejects duplicate /pair
    html = await getDash();
    assert.match(html, /تشغيل الاتصال/);
    assert.match(html, /فك الربط وإعادة الإعداد/);
    assert.equal((await postForm('/pair', { csrf }, cookie)).status, 400);

    // Start live worker
    assert.equal((await postForm('/start', { csrf }, cookie)).status, 303);
    assert.equal(live.runtime.status(tenantId), 'connected');

    return { tenantId, cookie, csrf, getDash };
  }

  const drvo = await onboardAndPair({
    login: 'drvo',
    label: 'DRVO Tech',
    bot: '201000000001',
    owner: '201000000002',
    extra: '201000000005',
    tgPhone: '201000000101'
  });

  const cut = await onboardAndPair({
    login: 'cut',
    label: 'CUT Salon',
    bot: '201000000003',
    owner: '201000000004',
    tgPhone: '201000000202'
  });

  // Route real messages in both tenants simultaneously with identical message IDs
  const ts = Math.floor(Date.now() / 1000) + 1;
  harness.activeSockets.get('201000000001').ev.emit('messages.upsert', {
    type: 'notify',
    messages: [{ key: { id: 'msg-1', remoteJid: '201000000005@s.whatsapp.net', fromMe: false }, messageTimestamp: ts, message: { conversation: 'hello from drvo friend' } }]
  });
  harness.activeSockets.get('201000000003').ev.emit('messages.upsert', {
    type: 'notify',
    messages: [{ key: { id: 'msg-1', remoteJid: '201000000004@s.whatsapp.net', fromMe: false }, messageTimestamp: ts, message: { conversation: 'hello from cut owner' } }]
  });
  await new Promise(r => setTimeout(r, 20));

  assert.equal(harness.sentToTg.get('1001').length, 1);
  assert.match(harness.sentToTg.get('1001')[0], /hello from drvo friend/);
  assert.equal(harness.sentToTg.get('2002').length, 1);
  assert.match(harness.sentToTg.get('2002')[0], /hello from cut owner/);

  for (const h of harness.tgHandlers.get('1001')) {
    h({ isPrivate: true, message: { id: 701, date: ts, senderId: '900', chatId: '900', replyTo: { replyToMsgId: 501 }, message: 'reply for drvo' } });
  }
  for (const h of harness.tgHandlers.get('2002')) {
    h({ isPrivate: true, message: { id: 702, date: ts, senderId: '900', chatId: '900', replyTo: { replyToMsgId: 501 }, message: 'reply for cut' } });
  }
  await new Promise(r => setTimeout(r, 20));

  assert.deepEqual(harness.sentToWa.get('201000000001'), [{ target: '201000000005@s.whatsapp.net', text: 'reply for drvo' }]);
  assert.deepEqual(harness.sentToWa.get('201000000003'), [{ target: '201000000004@s.whatsapp.net', text: 'reply for cut' }]);

  // Voice note (WA -> TG) and photo reply (TG -> WA) stay isolated to DRVO
  harness.activeSockets.get('201000000001').ev.emit('messages.upsert', {
    type: 'notify',
    messages: [{ key: { id: 'voice-1', remoteJid: '201000000005@s.whatsapp.net', fromMe: false }, messageTimestamp: ts + 1, message: { audioMessage: { ptt: true, seconds: 4, fileLength: 64 } } }]
  });
  await new Promise(r => setTimeout(r, 30));
  assert.equal(harness.sentFilesToTg.get('1001').length, 1);
  assert.equal(harness.sentFilesToTg.get('1001')[0].voiceNote, true);
  assert.equal(harness.sentFilesToTg.get('2002').length, 0);

  for (const h of harness.tgHandlers.get('1001')) {
    h({
      isPrivate: true,
      message: {
        id: 710,
        date: ts + 1,
        senderId: '900',
        chatId: '900',
        replyTo: { replyToMsgId: 601 },
        message: 'photo back',
        media: { className: 'MessageMediaPhoto', photo: { sizes: [{ size: 25 }] } }
      }
    });
  }
  await new Promise(r => setTimeout(r, 30));
  assert.equal(harness.sentToWa.get('201000000001').length, 2);
  assert.equal(harness.sentToWa.get('201000000001')[1].target, '201000000005@s.whatsapp.net');
  assert.equal(harness.sentToWa.get('201000000001')[1].caption, 'photo back');
  assert.equal(Buffer.isBuffer(harness.sentToWa.get('201000000001')[1].image), true);

  // Unlink CUT while DRVO stays connected
  assert.equal((await postForm('/stop', { csrf: cut.csrf }, cut.cookie)).status, 303);
  assert.equal(live.runtime.status(cut.tenantId), 'stopped');
  assert.equal((await postForm('/unlink', { csrf: cut.csrf }, cut.cookie)).status, 303);

  assert.equal(hasPairedSession({ stateRoot, tenantId: cut.tenantId }), false);
  assert.equal(live.db.binding(cut.tenantId), null);
  assert.equal(live.runtime.status(drvo.tenantId), 'connected');
  assert.equal(hasPairedSession({ stateRoot, tenantId: drvo.tenantId }), true);

  // CUT can now change its bot number cleanly
  assert.equal((await postForm('/numbers', { csrf: cut.csrf, bot: '201000000099', owner: '201000000004' }, cut.cookie)).status, 303);
  assert.equal(live.db.view(cut.tenantId).bot, '201000000099');

  // Server restart automatically restores DRVO (desired_running=1) but not CUT
  await live.close();
  const restarted = createLiveConnectServer({
    controlDir,
    stateRoot,
    routingDir,
    origin: ORIGIN,
    secure: true,
    masterKey,
    providerAuthorized: id => approved.has(id),
    loadSdk: harness.loadSdk,
    portalFactory: createPortal
  });
  t.after(async () => { await restarted.close(); });
  const restored = await restarted.restoreRunning();
  assert.deepEqual(restored, [drvo.tenantId]);
  assert.equal(restarted.runtime.status(drvo.tenantId), 'connected');
  assert.equal(restarted.runtime.status(cut.tenantId), 'stopped');
});

test('pilot runtime auto-reconnects after unexpected disconnect and stops cleanly on revocation', async t => {
  const tenantId = crypto.randomUUID();
  let authorized = true;
  let opens = 0;
  let triggerDisconnect = null;
  const runtime = createPilotRuntime({
    db: { pilotState: () => ({ consented: true }) },
    providerAuthorized: () => authorized,
    autoReconnect: true,
    reconnectBaseMs: 20,
    reconnectMaxMs: 40,
    open: async (_id, onClosed) => {
      opens += 1;
      triggerDisconnect = onClosed;
      return { close: async () => {} };
    }
  });
  t.after(() => runtime.close());

  await runtime.start(tenantId);
  assert.equal(opens, 1);
  assert.equal(runtime.status(tenantId), 'connected');

  triggerDisconnect();
  assert.equal(runtime.status(tenantId), 'reconnecting');
  await new Promise(r => setTimeout(r, 60));
  assert.equal(opens, 2);
  assert.equal(runtime.status(tenantId), 'connected');

  authorized = false;
  runtime.recheck();
  await new Promise(r => setTimeout(r, 30));
  assert.equal(runtime.status(tenantId), 'stopped');
});

test('unlinkWorkspace refuses to delete session if worker.lock is still present', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'drvo-unlink-lock-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const stateRoot = path.join(root, 'state');
  const tenantId = crypto.randomUUID();
  const dir = path.join(stateRoot, tenantId);
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  fs.writeFileSync(path.join(dir, 'worker.lock'), '', { mode: 0o600 });
  let unlinked = false;
  const db = { unlinkVerifiedAccounts() { unlinked = true; } };
  await assert.rejects(unlinkWorkspace({ db, stateRoot, tenantId }), /worker-still-running/);
  assert.equal(unlinked, false);
  assert.equal(fs.existsSync(dir), true);
});
