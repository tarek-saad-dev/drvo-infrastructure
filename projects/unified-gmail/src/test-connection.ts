import 'dotenv/config';
import { UnifiedAccountManager } from './account-manager.js';
import { GmailAccountConfig } from './types.js';

function loadAccountsFromEnv(): GmailAccountConfig[] {
  const raw = process.env.GMAIL_ACCOUNTS;
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed;
  } catch (err) {
    console.error('Failed to parse GMAIL_ACCOUNTS JSON in .env:', err);
    return [];
  }
}

async function main() {
  const accounts = loadAccountsFromEnv();
  if (accounts.length === 0) {
    console.log('No accounts configured in .env yet.');
    console.log('Copy .env.example to .env and add at least one Gmail account with its App Password.');
    process.exit(1);
  }

  const manager = new UnifiedAccountManager(accounts);

  console.log(`\nTesting connections for ${accounts.length} account(s)...\n`);
  const results = await manager.testAllConnections();
  for (const res of results) {
    const status = res.imapOk && res.smtpOk ? 'OK' : 'FAILED';
    console.log(
      `[${status}] ${res.email} — IMAP: ${res.imapOk ? 'OK' : 'FAIL'}, SMTP: ${
        res.smtpOk ? 'OK' : 'FAIL'
      }${
        res.totalMessages !== undefined
          ? ` (Total: ${res.totalMessages}, Unread: ${res.unreadMessages})`
          : ''
      }`
    );
    if (res.error) console.log(`   Error: ${res.error}`);
  }

  console.log('\nFetching latest 5 emails per account (Unified Inbox)...\n');
  const { emails, errors } = await manager.fetchUnifiedInbox(5);
  for (const err of errors) {
    console.error(`Fetch error for ${err.email}: ${err.error}`);
  }

  for (const mail of emails.slice(0, 15)) {
    const fromStr = mail.from[0]?.name || mail.from[0]?.address || 'Unknown';
    const unreadDot = mail.isRead ? ' ' : '*';
    console.log(
      `${unreadDot} [${mail.accountLabel}] ${mail.date.toLocaleString()} | ${fromStr} — ${mail.subject}`
    );
  }

  if (process.argv.includes('--watch')) {
    console.log('\nWatching all accounts in real time (IMAP IDLE)... Press Ctrl+C to stop.\n');
    manager.watchAll(
      (newEmails) => {
        for (const mail of newEmails) {
          const fromStr = mail.from[0]?.name || mail.from[0]?.address || 'Unknown';
          console.log(
            `[NEW EMAIL] [${mail.accountLabel}] ${fromStr} — ${mail.subject}\n   ${mail.snippet}`
          );
        }
      },
      (accountId, err) => {
        console.error(`[WATCH ERROR] (${accountId}): ${err.message}`);
      }
    );

    process.on('SIGINT', async () => {
      console.log('\nStopping watchers...');
      await manager.stopAllWatchers();
      process.exit(0);
    });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
