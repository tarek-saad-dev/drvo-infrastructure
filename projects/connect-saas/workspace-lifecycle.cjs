'use strict';
// Per-tenant encrypted vault key derivation, session inspection, and safe local unlink.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

const uuid = x => typeof x === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(x);

function assertPrivateDir(dir) {
  if (typeof dir !== 'string' || !path.isAbsolute(dir)) throw Error('private-state-required');
  const st = fs.lstatSync(dir);
  if (!st.isDirectory() || (st.mode & 0o077)) throw Error('private-state-required');
}

function loadMasterKeyFile(filename) {
  if (typeof filename !== 'string' || !path.isAbsolute(filename)) throw Error('invalid-master-key');
  const flags = fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0) | (fs.constants.O_NONBLOCK || 0);
  const fd = fs.openSync(filename, flags);
  try {
    const st = fs.fstatSync(fd);
    if (!st.isFile() || (st.mode & 0o077) || st.size !== 32) throw Error('invalid-master-key');
    if (typeof process.getuid === 'function' && ![0, process.getuid()].includes(st.uid)) throw Error('invalid-master-key');
    return fs.readFileSync(fd);
  } finally {
    fs.closeSync(fd);
  }
}

function createKeyRing({ masterKey }) {
  if (!Buffer.isBuffer(masterKey) || masterKey.length !== 32) throw Error('invalid-master-key');
  const secret = Buffer.from(masterKey);
  let closed = false;
  return {
    forTenant(tenantId) {
      if (closed) throw Error('keyring-closed');
      if (!uuid(tenantId)) throw Error('workspace-required');
      const derived = crypto.hkdfSync('sha256', secret, Buffer.from(tenantId, 'utf8'), Buffer.from('drvo-connect-tenant-vault-v1', 'utf8'), 32);
      return Buffer.from(derived);
    },
    close() {
      if (!closed) {
        closed = true;
        secret.fill(0);
      }
    }
  };
}

function hasPairedSession({ stateRoot, tenantId }) {
  if (!uuid(tenantId) || typeof stateRoot !== 'string' || !path.isAbsolute(stateRoot)) return false;
  const dir = path.join(stateRoot, tenantId);
  try {
    assertPrivateDir(stateRoot);
    assertPrivateDir(dir);
    return fs.existsSync(path.join(dir, 'session.sqlite')) || fs.existsSync(path.join(dir, 'setup-complete'));
  } catch {
    return false;
  }
}

async function unlinkWorkspace({ db, stateRoot, tenantId, pairing = null, runtime = null }) {
  if (!uuid(tenantId) || typeof stateRoot !== 'string' || !path.isAbsolute(stateRoot)) throw Error('workspace-required');
  assertPrivateDir(stateRoot);
  pairing?.cancel(tenantId);
  if (runtime) await runtime.stop(tenantId);
  const dir = path.join(stateRoot, tenantId);
  if (fs.existsSync(dir)) {
    const st = fs.lstatSync(dir);
    if (!st.isDirectory() || (st.mode & 0o077)) throw Error('private-state-required');
    if (fs.existsSync(path.join(dir, 'worker.lock'))) throw Error('worker-still-running');
    fs.rmSync(dir, { recursive: true, force: false });
  }
  db.unlinkVerifiedAccounts(tenantId);
  return true;
}

module.exports = { loadMasterKeyFile, createKeyRing, hasPairedSession, unlinkWorkspace };
