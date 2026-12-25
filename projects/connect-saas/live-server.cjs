'use strict';
// Unified live multi-tenant DRVO Connect server logic.
// Wires invite/auth dashboard, encrypted per-tenant pairing, isolated runtime workers,
// verified identity binding, and safe local unlink without modifying the personal bridge.
const fs = require('node:fs');
const path = require('node:path');
const { store, createApp } = require('./app.cjs');
const { createRegistry } = require('./relay.cjs');
const { pairWorkspace, createPairingManager } = require('./pairing.cjs');
const { openPairedWorkspace, existingSdk } = require('./paired-workspace.cjs');
const { createPilotRuntime } = require('./pilot-runtime.cjs');
const { createProviderAuthorization } = require('./provider-authorization.cjs');
const { loadMasterKeyFile, createKeyRing, hasPairedSession, unlinkWorkspace } = require('./workspace-lifecycle.cjs');

function ensurePrivateDir(dir) {
  if (typeof dir !== 'string' || !path.isAbsolute(dir)) throw Error('absolute-private-dir-required');
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  const st = fs.lstatSync(dir);
  if (!st.isDirectory() || (st.mode & 0o077)) throw Error('private-state-required');
}

function createLiveConnectServer({
  controlDir,
  stateRoot,
  routingDir,
  origin,
  basePath = '',
  secure = true,
  masterKey,
  providerAuthorized = () => false,
  maxActive = 5,
  maxConcurrentPairing = 3,
  checkIntervalMs = 1000,
  timeoutMs = 30000,
  autoReconnect = true,
  reconnectBaseMs = 2000,
  reconnectMaxMs = 30000,
  loadSdk = existingSdk,
  portalFactory
}) {
  if (!origin || typeof origin !== 'string') throw Error('origin-required');
  ensurePrivateDir(controlDir);
  ensurePrivateDir(stateRoot);
  ensurePrivateDir(routingDir);

  const keyRing = createKeyRing({ masterKey });
  let db;
  try {
    db = store(controlDir);
  } catch (err) {
    keyRing.close();
    throw err;
  }

  const registry = createRegistry({ db, dir: routingDir, maxTenants: maxActive, requireConsent: true, fallbackToSinglePending: true });

  const pairing = createPairingManager({
    db,
    stateRoot,
    providerAuthorized,
    portalFactory,
    basePath,
    maxConcurrent: maxConcurrentPairing,
    getVaultKey: tenantId => keyRing.forTenant(tenantId),
    performPair: opts => pairWorkspace({ ...opts, loadSdk })
  });

  const runtime = createPilotRuntime({
    db,
    providerAuthorized,
    maxActive,
    checkIntervalMs,
    autoReconnect,
    reconnectBaseMs,
    reconnectMaxMs,
    open: async (tenantId, onClosed) => {
      const vaultKey = keyRing.forTenant(tenantId);
      try {
        return await openPairedWorkspace({
          db,
          registry,
          stateRoot,
          tenantId,
          approvedUse: true,
          providerAuthorized,
          loadSdk,
          timeoutMs,
          vaultKey,
          onClosed
        });
      } finally {
        vaultKey.fill(0);
      }
    }
  });

  const unlink = tenantId => unlinkWorkspace({ db, stateRoot, tenantId, pairing, runtime });
  const hasSession = tenantId => Boolean(db.binding(tenantId)) && hasPairedSession({ stateRoot, tenantId });

  const server = createApp({
    db,
    origin,
    basePath,
    secure,
    pairing,
    runtime,
    providerAuthorized,
    unlink,
    hasSession
  });

  let closed = false;
  async function close() {
    if (closed) return;
    closed = true;
    pairing.close();
    try {
      await runtime.close();
    } finally {
      try {
        if (server.listening) await new Promise(resolve => server.close(resolve));
      } finally {
        keyRing.close();
        db.close();
      }
    }
  }

  async function restoreRunning() {
    const started = [];
    for (const tenantId of db.desiredRunningTenants()) {
      if (!providerAuthorized(tenantId) || !db.pilotState(tenantId)?.consented || !hasSession(tenantId)) continue;
      try {
        await runtime.start(tenantId);
        started.push(tenantId);
      } catch {
        // Leave other tenants unaffected if one session fails to start.
      }
    }
    return started;
  }

  return { server, db, pairing, runtime, unlink, hasSession, restoreRunning, close };
}

if (require.main === module) {
  process.umask(0o077);
  const controlDir = process.env.CONNECT_CONTROL_DIR;
  const stateRoot = process.env.CONNECT_STATE_ROOT;
  const routingDir = process.env.CONNECT_ROUTING_DIR;
  const origin = process.env.CONNECT_ORIGIN;
  const basePath = process.env.CONNECT_BASE_PATH || '';
  const approvalFile = process.env.CONNECT_APPROVAL_FILE;
  const keyFile = process.env.CONNECT_MASTER_KEY_FILE || (process.env.CREDENTIALS_DIRECTORY ? path.join(process.env.CREDENTIALS_DIRECTORY, 'master-key') : '');
  const port = Number(process.env.CONNECT_PORT || '18443');
  const host = process.env.CONNECT_HOST || '127.0.0.1';

  if (!approvalFile || !path.isAbsolute(approvalFile)) throw Error('approval-file-required');
  const masterKey = loadMasterKeyFile(keyFile);
  let instance;
  try {
    const providerAuthorized = createProviderAuthorization({
      filename: approvalFile,
      ownerUid: process.env.CONNECT_APPROVAL_UID ? Number(process.env.CONNECT_APPROVAL_UID) : 0
    });
    instance = createLiveConnectServer({
      controlDir,
      stateRoot,
      routingDir,
      origin,
      basePath,
      secure: true,
      masterKey,
      providerAuthorized
    });
  } finally {
    masterKey.fill(0);
  }

  let shuttingDown = false;
  const shutdown = async () => {
    if (shuttingDown) return;
    shuttingDown = true;
    try {
      await instance.close();
    } finally {
      process.exit(0);
    }
  };
  process.once('SIGINT', shutdown);
  process.once('SIGTERM', shutdown);
  instance.server.listen(port, host, () => {
    console.log(`DRVO Connect live server listening on ${host}:${port}`);
    void instance.restoreRunning().catch(() => {});
  });
}

module.exports = { createLiveConnectServer };
