'use strict';
// Internal control loop; provider permissions are checked by operator-owned configuration.
function createPilotRuntime({
  db,
  providerAuthorized = () => false,
  open,
  maxActive = 3,
  checkIntervalMs = 1000,
  autoReconnect = false,
  reconnectBaseMs = 2000,
  reconnectMaxMs = 30000
}) {
  const workers = new Map();
  let timer = null;
  let closingAll = false;

  function isValid(id) {
    try {
      return Boolean(providerAuthorized(id) && db.pilotState(id)?.consented);
    } catch {
      return false;
    }
  }

  function clearReconnect(entry) {
    if (entry.reconnectTimer) {
      clearTimeout(entry.reconnectTimer);
      entry.reconnectTimer = null;
    }
  }

  function recheck() {
    for (const id of [...workers.keys()]) {
      if (!isValid(id)) void stop(id).catch(() => {});
    }
    if (!workers.size && timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  function status(id) {
    return workers.get(id)?.phase || 'stopped';
  }

  function scheduleReconnect(id, entry) {
    if (!autoReconnect || closingAll || entry.stopping || workers.get(id) !== entry) {
      if (workers.get(id) === entry) {
        entry.phase = 'stopped';
        if (!entry.stopping) workers.delete(id);
      }
      return;
    }
    if (!isValid(id)) {
      if (workers.get(id) === entry && !entry.stopping) workers.delete(id);
      return;
    }
    const delay = Math.min(reconnectBaseMs * (2 ** entry.attempts), reconnectMaxMs);
    entry.attempts += 1;
    entry.phase = 'reconnecting';
    entry.worker = null;
    clearReconnect(entry);
    entry.reconnectTimer = setTimeout(() => {
      entry.reconnectTimer = null;
      if (closingAll || entry.stopping || workers.get(id) !== entry) return;
      if (!isValid(id)) {
        workers.delete(id);
        return;
      }
      void connectAttempt(id, entry, true);
    }, delay);
    entry.reconnectTimer.unref();
  }

  async function connectAttempt(id, entry, isReconnect) {
    entry.phase = 'starting';
    function disconnected() {
      if (workers.get(id) !== entry) return;
      if (entry.stopping) {
        entry.phase = 'stopped';
        return;
      }
      if (autoReconnect && !closingAll) {
        scheduleReconnect(id, entry);
      } else {
        entry.phase = 'stopped';
        workers.delete(id);
      }
    }
    entry.ready = Promise.resolve().then(() => open(id, disconnected));
    try {
      const worker = await entry.ready;
      entry.worker = worker;
      if (entry.stopping || closingAll || !isValid(id)) {
        if (!entry.stopping) await stop(id);
        return;
      }
      // An early disconnect must not re-add a completed worker.
      if (workers.get(id) === entry) {
        entry.attempts = 0;
        entry.phase = 'connected';
      } else {
        await worker.close();
      }
    } catch {
      if (workers.get(id) !== entry || entry.stopping) return;
      if (isReconnect && autoReconnect && !closingAll && isValid(id)) {
        scheduleReconnect(id, entry);
        return;
      }
      workers.delete(id);
      if (!isReconnect) throw Error('pilot-start-failed');
    }
  }

  async function start(id) {
    if (closingAll || !isValid(id)) throw Error('pilot-not-authorized');
    if (workers.has(id) || workers.size >= maxActive) throw Error('pilot-busy');
    const entry = { phase: 'starting', worker: null, attempts: 0, reconnectTimer: null, ready: Promise.resolve(null) };
    workers.set(id, entry);
    if (!timer) {
      timer = setInterval(recheck, checkIntervalMs);
      timer.unref();
    }
    await connectAttempt(id, entry, false);
  }

  function stop(id) {
    const entry = workers.get(id);
    if (!entry) return Promise.resolve();
    if (entry.stopping) return entry.stopping;
    clearReconnect(entry);
    entry.phase = 'stopping';
    entry.stopping = entry.ready
      .then(worker => (worker ? worker.close() : undefined), () => {})
      .then(
        () => {
          clearReconnect(entry);
          if (workers.get(id) === entry) workers.delete(id);
        },
        () => {
          entry.phase = 'error';
          throw Error('pilot-stop-failed');
        }
      );
    return entry.stopping;
  }

  return {
    status,
    start,
    stop,
    recheck,
    async close() {
      closingAll = true;
      if (timer) {
        clearInterval(timer);
        timer = null;
      }
      await Promise.all([...workers.keys()].map(stop));
    }
  };
}

module.exports = { createPilotRuntime };
