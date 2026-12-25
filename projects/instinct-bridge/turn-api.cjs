'use strict';
const http = require('node:http');
const { createHash, randomBytes, timingSafeEqual } = require('node:crypto');
const { requestCaption } = require('./number-routing.cjs');

const TAG_PATTERN = /\[DRVO:[0-9a-f]{32}\]/g;
const ENVELOPE_ID_PATTERN = /^[a-zA-Z0-9_-]{8,64}$/;

function sha256(value) {
  return createHash('sha256').update(String(value || ''), 'utf8').digest();
}

function safeTokenEqual(provided, expected) {
  if (!provided || !expected) return false;
  return timingSafeEqual(sha256(provided), sha256(expected));
}

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
    'x-content-type-options': 'nosniff',
  });
  res.end(body);
}

function clampTimeout(raw) {
  const n = Number(raw);
  if (!Number.isFinite(n)) return 25_000;
  return Math.max(5_000, Math.min(90_000, Math.trunc(n)));
}

async function readJsonBody(req, maxBytes) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > maxBytes) {
      throw Object.assign(new Error('BODY_TOO_LARGE'), { status: 413 });
    }
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString('utf8');
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('INVALID_JSON');
    }
    return parsed;
  } catch {
    throw Object.assign(new Error('INVALID_JSON'), { status: 400 });
  }
}

/**
 * Internal localhost-only HTTP API for DRVO AutoRespond sealed-envelope turns.
 * Uses strict cryptographic tag + Telegram replyId correlation so concurrent
 * tenants/callers can never receive each other's replies.
 */
function createTurnApi({
  token,
  sendTelegram,
  isReady = () => true,
  maxInFlight = 16,
  maxBodyBytes = 96 * 1024,
  now = Date.now,
}) {
  if (!token || typeof token !== 'string' || token.trim().length < 16) {
    throw new Error('turn-api-token-must-be-at-least-16-chars');
  }
  const expectedToken = token.trim();
  /** @type {Map<string, {envelopeId:string, tag:string, telegramMsgIds:Set<string>, startedAt:number, resolve:Function, reject:Function, timer:NodeJS.Timeout}>} */
  const pendingByTag = new Map();

  function findByReplyId(replyId) {
    if (replyId == null) return null;
    const id = String(replyId);
    for (const entry of pendingByTag.values()) {
      if (entry.telegramMsgIds.has(id)) return entry;
    }
    return null;
  }

  /**
   * Attempts to match an incoming Telegram message from Instinct to a pending
   * DRVO turn. Returns true if consumed (must NOT be forwarded to WhatsApp).
   */
  function handleTelegramMessage(message) {
    if (!message || typeof message.text !== 'string') return false;
    const rawText = message.text;
    const tags = [...new Set(rawText.match(TAG_PATTERN) || [])];
    const byReply = findByReplyId(message.replyId);
    const byTag =
      tags.length === 1 && rawText.trimStart().startsWith(tags[0])
        ? pendingByTag.get(tags[0]) || null
        : null;

    // Never guess when multiple tags appear or replyId and tag conflict.
    if (tags.length > 1 || (tags.length === 1 && !byTag) || (byReply && byTag && byReply !== byTag)) {
      return false;
    }

    const matched = byReply || byTag;
    if (!matched) return false;

    clearTimeout(matched.timer);
    pendingByTag.delete(matched.tag);

    const cleanedText = rawText.replaceAll(matched.tag, '').trim();
    matched.resolve({
      envelopeId: matched.envelopeId,
      text: cleanedText,
      latencyMs: Math.max(0, now() - matched.startedAt),
    });
    return true;
  }

  function rejectAll(code = 'BRIDGE_STOPPING') {
    for (const entry of pendingByTag.values()) {
      clearTimeout(entry.timer);
      entry.reject(Object.assign(new Error(code), { status: 503 }));
    }
    pendingByTag.clear();
  }

  const server = http.createServer(async (req, res) => {
    try {
      const auth = req.headers.authorization || '';
      const provided = auth.startsWith('Bearer ') ? auth.slice(7).trim() : '';
      if (!safeTokenEqual(provided, expectedToken)) {
        return sendJson(res, 401, { ok: false, error: 'UNAUTHORIZED' });
      }

      const route = new URL(req.url || '/', 'http://127.0.0.1').pathname;

      if (req.method === 'GET' && route === '/health') {
        return sendJson(res, 200, {
          ok: true,
          ready: Boolean(isReady()),
          inFlight: pendingByTag.size,
        });
      }

      if (req.method !== 'POST' || route !== '/v1/instinct/turn') {
        return sendJson(res, 404, { ok: false, error: 'NOT_FOUND' });
      }

      if (!isReady()) {
        return sendJson(res, 503, { ok: false, error: 'BRIDGE_NOT_READY' });
      }

      if (pendingByTag.size >= maxInFlight) {
        return sendJson(res, 429, { ok: false, error: 'QUEUE_FULL' });
      }

      const body = await readJsonBody(req, maxBodyBytes);
      const envelopeId = typeof body.envelopeId === 'string' ? body.envelopeId.trim() : '';
      const prompt = typeof body.prompt === 'string' ? body.prompt.trim() : '';
      const timeoutMs = clampTimeout(body.timeoutMs);

      if (!ENVELOPE_ID_PATTERN.test(envelopeId)) {
        return sendJson(res, 400, { ok: false, error: 'INVALID_ENVELOPE_ID' });
      }
      if (!prompt || prompt.length > 65_536) {
        return sendJson(res, 400, { ok: false, error: 'INVALID_PROMPT' });
      }

      const tag = `[DRVO:${randomBytes(16).toString('hex')}]`;
      const startedAt = now();

      const turnPromise = new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
          pendingByTag.delete(tag);
          reject(Object.assign(new Error('INSTINCT_TIMEOUT'), { status: 504 }));
        }, timeoutMs);

        pendingByTag.set(tag, {
          envelopeId,
          tag,
          telegramMsgIds: new Set(),
          startedAt,
          resolve,
          reject,
          timer,
        });
      });

      const entry = pendingByTag.get(tag);
      try {
        const sent = await sendTelegram(requestCaption(tag, prompt));
        if (entry && sent?.id != null && /^\d+$/.test(String(sent.id))) {
          entry.telegramMsgIds.add(String(sent.id));
        }
      } catch {
        if (entry) {
          clearTimeout(entry.timer);
          pendingByTag.delete(tag);
        }
        return sendJson(res, 502, { ok: false, error: 'TELEGRAM_SEND_FAILED' });
      }

      const result = await turnPromise;
      return sendJson(res, 200, {
        ok: true,
        envelopeId: result.envelopeId,
        text: result.text,
        latencyMs: result.latencyMs,
      });
    } catch (err) {
      const status = typeof err?.status === 'number' ? err.status : 500;
      const code = typeof err?.message === 'string' && err.message ? err.message : 'INTERNAL_ERROR';
      if (!res.headersSent) {
        return sendJson(res, status, { ok: false, error: code });
      }
    }
  });

  server.requestTimeout = 95_000;
  server.headersTimeout = 10_000;

  return {
    server,
    handleTelegramMessage,
    rejectAll,
    stats: () => ({ inFlight: pendingByTag.size }),
  };
}

module.exports = { createTurnApi };
