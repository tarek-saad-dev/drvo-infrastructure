'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { createTurnApi } = require('./turn-api.cjs');

const TEST_TOKEN = 'test-internal-turn-token-1234567890';

async function startServer(api) {
  await new Promise((resolve) => api.server.listen(0, '127.0.0.1', resolve));
  const addr = api.server.address();
  return `http://127.0.0.1:${addr.port}`;
}

test('rejects unauthenticated requests and serves authenticated health check', async () => {
  const api = createTurnApi({
    token: TEST_TOKEN,
    sendTelegram: async () => ({ id: 100 }),
    isReady: () => true,
  });
  const baseUrl = await startServer(api);
  try {
    const unauth = await fetch(`${baseUrl}/health`);
    assert.equal(unauth.status, 401);

    const health = await fetch(`${baseUrl}/health`, {
      headers: { Authorization: `Bearer ${TEST_TOKEN}` },
    });
    assert.equal(health.status, 200);
    const body = await health.json();
    assert.deepEqual(body, { ok: true, ready: true, inFlight: 0 });
  } finally {
    api.rejectAll();
    api.server.close();
  }
});

test('correlates concurrent turns strictly without cross-tenant mixing', async () => {
  const sentCaptions = [];
  let nextId = 500;
  const api = createTurnApi({
    token: TEST_TOKEN,
    isReady: () => true,
    sendTelegram: async (caption) => {
      const id = ++nextId;
      sentCaptions.push({ id, caption });
      return { id };
    },
  });
  const baseUrl = await startServer(api);

  try {
    const reqA = fetch(`${baseUrl}/v1/instinct/turn`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${TEST_TOKEN}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        envelopeId: 'env_tenant_a_0001',
        prompt: 'Tenant A prompt',
        timeoutMs: 5000,
      }),
    });

    const reqB = fetch(`${baseUrl}/v1/instinct/turn`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${TEST_TOKEN}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        envelopeId: 'env_tenant_b_0002',
        prompt: 'Tenant B prompt',
        timeoutMs: 5000,
      }),
    });

    // Wait until both messages are dispatched to Telegram
    while (sentCaptions.length < 2) {
      await new Promise((r) => setTimeout(r, 10));
    }

    const tagA = sentCaptions[0].caption.match(/\[DRVO:[0-9a-f]{32}\]/)[0];
    const tagB = sentCaptions[1].caption.match(/\[DRVO:[0-9a-f]{32}\]/)[0];
    assert.notEqual(tagA, tagB);

    // Reply containing both tags must be refused (never misrouted!)
    const ambiguous = api.handleTelegramMessage({
      id: '900',
      text: `${tagA} ${tagB} leaked`,
    });
    assert.equal(ambiguous, false);

    // Reply out of order: B first via tag, then A via replyId
    assert.equal(
      api.handleTelegramMessage({
        id: '901',
        text: `${tagB} {"type":"reply","text":"Reply for B"}`,
      }),
      true,
    );
    assert.equal(
      api.handleTelegramMessage({
        id: '902',
        replyId: String(sentCaptions[0].id),
        text: '{"type":"reply","text":"Reply for A"}',
      }),
      true,
    );

    const [resA, resB] = await Promise.all([reqA, reqB]);
    assert.equal(resA.status, 200);
    assert.equal(resB.status, 200);
    const jsonA = await resA.json();
    const jsonB = await resB.json();

    assert.equal(jsonA.envelopeId, 'env_tenant_a_0001');
    assert.equal(jsonA.text, '{"type":"reply","text":"Reply for A"}');
    assert.equal(jsonB.envelopeId, 'env_tenant_b_0002');
    assert.equal(jsonB.text, '{"type":"reply","text":"Reply for B"}');
    assert.equal(api.stats().inFlight, 0);
  } finally {
    api.rejectAll();
    api.server.close();
  }
});
