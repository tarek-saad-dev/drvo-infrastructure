import 'dotenv/config';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import express from 'express';
import cookieParser from 'cookie-parser';
import {
  clearSessionCookie,
  isAuthenticated,
  isPasswordConfigured,
  requireAuth,
  setSessionCookie,
  setupInitialPassword,
  verifyAppPassword,
} from './auth.js';
import { MailSyncService } from './sync-service.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

export function createApp(syncService: MailSyncService) {
  const app = express();
  app.use(express.json({ limit: '2mb' }));
  app.use(cookieParser());

  // --- Health ---
  app.get('/api/health', (_req, res) => {
    res.json({ ok: true, service: 'drvo-unified-gmail' });
  });

  // --- Auth routes ---
  app.get('/api/auth/me', (req, res) => {
    const needsSetup = !isPasswordConfigured(syncService.db);
    res.json({ authenticated: !needsSetup && isAuthenticated(req), needsSetup });
  });

  app.post('/api/auth/setup', (req, res) => {
    const password = typeof req.body?.password === 'string' ? req.body.password : '';
    try {
      setupInitialPassword(syncService.db, password);
      setSessionCookie(res);
      res.status(201).json({ ok: true });
    } catch (err) {
      res.status(400).json({ error: err instanceof Error ? err.message : 'Setup failed' });
    }
  });

  app.post('/api/auth/login', (req, res) => {
    const password = typeof req.body?.password === 'string' ? req.body.password : '';
    try {
      if (!isPasswordConfigured(syncService.db)) {
        res.status(400).json({ error: 'Initial setup required' });
        return;
      }
      if (!verifyAppPassword(syncService.db, password)) {
        res.status(401).json({ error: 'Invalid password' });
        return;
      }
      setSessionCookie(res);
      res.json({ ok: true });
    } catch (err) {
      res.status(500).json({ error: err instanceof Error ? err.message : 'Auth config error' });
    }
  });

  app.post('/api/auth/logout', (_req, res) => {
    clearSessionCookie(res);
    res.json({ ok: true });
  });

  // --- Protected API routes ---
  app.get('/api/accounts', requireAuth, (_req, res) => {
    res.json({ accounts: syncService.listAccounts() });
  });

  app.post('/api/accounts', requireAuth, async (req, res) => {
    const { label, color, email, appPassword } = req.body ?? {};
    if (!email || !appPassword) {
      res.status(400).json({ error: 'Email and App Password are required.' });
      return;
    }
    try {
      const result = await syncService.addAccount({
        label: String(label || ''),
        color: color ? String(color) : undefined,
        email: String(email),
        appPassword: String(appPassword),
      });
      res.status(201).json(result);
    } catch (err) {
      res.status(400).json({
        error: err instanceof Error ? err.message : 'Failed to connect Gmail account.',
      });
    }
  });

  app.delete('/api/accounts/:id', requireAuth, async (req, res) => {
    const deleted = await syncService.removeAccount(String(req.params.id));
    if (!deleted) {
      res.status(404).json({ error: 'Account not found' });
      return;
    }
    res.json({ ok: true });
  });

  app.get('/api/emails', requireAuth, (req, res) => {
    const accountId = typeof req.query.accountId === 'string' ? req.query.accountId : undefined;
    const q = typeof req.query.q === 'string' ? req.query.q : undefined;
    const unreadOnly = req.query.unreadOnly === 'true';
    const limit = req.query.limit ? Number(req.query.limit) : 50;
    const offset = req.query.offset ? Number(req.query.offset) : 0;

    const emails = syncService.queryEmails({ accountId, q, unreadOnly, limit, offset });
    res.json({ emails });
  });

  app.get('/api/emails/:id', requireAuth, async (req, res) => {
    const id = decodeURIComponent(String(req.params.id));
    const email = syncService.getEmailById(id);
    if (!email) {
      res.status(404).json({ error: 'Email not found' });
      return;
    }

    if (!email.isRead) {
      await syncService.setEmailRead(id, true);
      email.isRead = true;
    }

    res.json({ email });
  });

  app.patch('/api/emails/:id/read', requireAuth, async (req, res) => {
    const id = decodeURIComponent(String(req.params.id));
    const isRead = Boolean(req.body?.isRead);
    const updated = await syncService.setEmailRead(id, isRead);
    if (!updated) {
      res.status(404).json({ error: 'Email not found' });
      return;
    }
    res.json({ ok: true, isRead });
  });

  app.post('/api/emails/send', requireAuth, async (req, res) => {
    const { accountId, to, cc, bcc, subject, text, html, inReplyTo, references } = req.body ?? {};
    if (!accountId || !to || !subject) {
      res.status(400).json({ error: 'accountId, to, and subject are required.' });
      return;
    }
    try {
      const result = await syncService.sendEmail({
        accountId: String(accountId),
        to,
        cc,
        bcc,
        subject: String(subject),
        text: text ? String(text) : undefined,
        html: html ? String(html) : undefined,
        inReplyTo: inReplyTo ? String(inReplyTo) : undefined,
        references: Array.isArray(references) ? references : undefined,
      });
      res.json({ ok: true, ...result });
    } catch (err) {
      res.status(400).json({
        error: err instanceof Error ? err.message : 'Failed to send email.',
      });
    }
  });

  app.post('/api/sync', requireAuth, async (_req, res) => {
    const result = await syncService.syncAll();
    res.json(result);
  });

  // --- Server-Sent Events (SSE) for real-time updates ---
  app.get('/api/events', requireAuth, (req, res) => {
    res.setHeader('Content-Type', 'text/event-stream');
    res.setHeader('Cache-Control', 'no-cache');
    res.setHeader('Connection', 'keep-alive');
    res.flushHeaders();

    res.write(`data: ${JSON.stringify({ type: 'connected' })}\n\n`);

    const onEvent = (payload: unknown) => {
      res.write(`data: ${JSON.stringify(payload)}\n\n`);
    };

    const heartbeat = setInterval(() => {
      res.write(': ping\n\n');
    }, 25000);

    syncService.on('event', onEvent);

    req.on('close', () => {
      clearInterval(heartbeat);
      syncService.off('event', onEvent);
    });
  });

  // --- Static Frontend ---
  const publicDir = path.resolve(__dirname, '..', 'public');
  app.use(express.static(publicDir));
  app.get('/{*splat}', (_req, res) => {
    res.sendFile(path.join(publicDir, 'index.html'));
  });

  return app;
}

const isDirectRun =
  process.argv[1] && path.resolve(process.argv[1]) === path.resolve(__filename);

if (isDirectRun) {
  const port = Number(process.env.PORT || 3000);
  const syncService = new MailSyncService();

  syncService
    .init()
    .then(() => {
      const app = createApp(syncService);
      const server = app.listen(port, '0.0.0.0', () => {
        console.log(`Unified Gmail server listening on http://0.0.0.0:${port}`);
      });

      const shutdown = async () => {
        console.log('\nShutting down...');
        server.close();
        await syncService.shutdown();
        process.exit(0);
      };

      process.on('SIGINT', shutdown);
      process.on('SIGTERM', shutdown);
    })
    .catch((err) => {
      console.error('Failed to start server:', err);
      process.exit(1);
    });
}
