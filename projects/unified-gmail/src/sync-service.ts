import crypto from 'node:crypto';
import { EventEmitter } from 'node:events';
import { UnifiedAccountManager } from './account-manager.js';
import { decryptSecret, encryptSecret, normalizeAppPassword } from './crypto.js';
import { AppDatabase, EmailQueryOptions } from './db.js';
import { GmailClient } from './gmail-client.js';
import { ConnectionTestResult, EmailMessage, SendEmailInput } from './types.js';

export interface AddAccountInput {
  label: string;
  color?: string;
  email: string;
  appPassword: string;
}

export class MailSyncService extends EventEmitter {
  public readonly db: AppDatabase;
  private readonly manager: UnifiedAccountManager;
  private readonly initialLimit: number;
  private isSyncing = false;

  constructor(db?: AppDatabase) {
    super();
    this.db = db ?? new AppDatabase();
    this.manager = new UnifiedAccountManager();
    this.initialLimit = Number(process.env.INITIAL_SYNC_LIMIT || 30);
  }

  async init(): Promise<void> {
    const stored = this.db.listAccounts();
    for (const acc of stored) {
      try {
        const appPassword = decryptSecret(acc.encryptedAppPassword);
        this.manager.addAccount({
          id: acc.id,
          label: acc.label,
          color: acc.color,
          email: acc.email,
          appPassword,
        });
      } catch (err) {
        console.error(`[SyncService] Failed to decrypt account ${acc.email}:`, err);
      }
    }

    this.startWatchers();

    // Trigger non-blocking background sync on startup
    void this.syncAll().catch((err) => {
      console.error('[SyncService] Startup sync failed:', err);
    });
  }

  private startWatchers(): void {
    this.manager.watchAll(
      async (emails) => {
        this.db.upsertEmails(emails);
        this.emit('event', {
          type: 'new_emails',
          count: emails.length,
          emails: emails.map((e) => ({ ...e, textBody: undefined, htmlBody: undefined })),
        });
      },
      (accountId, err) => {
        console.error(`[IMAP Watch] (${accountId}):`, err.message);
      }
    );
  }

  listAccounts() {
    return this.db.listAccounts().map((a) => ({
      id: a.id,
      label: a.label,
      color: a.color,
      email: a.email,
      unreadCount: a.unreadCount ?? 0,
      totalCount: a.totalCount ?? 0,
    }));
  }

  async addAccount(input: AddAccountInput): Promise<{
    account: { id: string; label: string; color: string; email: string };
    test: ConnectionTestResult;
    syncedCount: number;
  }> {
    const email = input.email.trim().toLowerCase();
    const label = input.label.trim() || email.split('@')[0];
    const color = input.color?.trim() || '#3b82f6';
    const cleanPass = normalizeAppPassword(input.appPassword);
    const id = `acc_${crypto.randomBytes(6).toString('hex')}`;

    const config = { id, label, color, email, appPassword: cleanPass };
    const probe = new GmailClient(config);
    const test = await probe.testConnection();

    if (!test.imapOk || !test.smtpOk) {
      throw new Error(test.error || 'Failed to verify Gmail IMAP/SMTP credentials.');
    }

    const encryptedAppPassword = encryptSecret(cleanPass);
    this.db.upsertAccount({ id, label, color, email, encryptedAppPassword });
    this.manager.addAccount(config);

    // Fetch initial emails
    const recent = await probe.fetchRecentEmails(this.initialLimit);
    this.db.upsertEmails(recent);

    // Start real-time watcher for the newly added account
    this.startWatchers();
    this.emit('event', { type: 'accounts_changed' });

    return {
      account: { id, label, color, email },
      test,
      syncedCount: recent.length,
    };
  }

  async removeAccount(accountId: string): Promise<boolean> {
    await this.manager.removeAccount(accountId);
    const deleted = this.db.deleteAccount(accountId);
    if (deleted) {
      this.emit('event', { type: 'accounts_changed' });
    }
    return deleted;
  }

  async syncAll(): Promise<{ syncedCount: number; errors: { email: string; error: string }[] }> {
    if (this.isSyncing) {
      return { syncedCount: 0, errors: [] };
    }
    this.isSyncing = true;
    this.emit('event', { type: 'sync_status', syncing: true });

    let syncedCount = 0;
    const errors: { email: string; error: string }[] = [];

    try {
      const stored = this.db.listAccounts();
      await Promise.all(
        stored.map(async (acc) => {
          try {
            const appPassword = decryptSecret(acc.encryptedAppPassword);
            const client = new GmailClient({
              id: acc.id,
              label: acc.label,
              color: acc.color,
              email: acc.email,
              appPassword,
            });

            const fetched =
              acc.lastUid > 0
                ? await client.fetchEmailsSinceUid(acc.lastUid)
                : await client.fetchRecentEmails(this.initialLimit);

            if (fetched.length > 0) {
              this.db.upsertEmails(fetched);
              syncedCount += fetched.length;
            }
          } catch (err) {
            errors.push({
              email: acc.email,
              error: err instanceof Error ? err.message : String(err),
            });
          }
        })
      );

      if (syncedCount > 0) {
        this.emit('event', { type: 'sync_complete', syncedCount });
      }
    } finally {
      this.isSyncing = false;
      this.emit('event', { type: 'sync_status', syncing: false });
    }

    return { syncedCount, errors };
  }

  queryEmails(opts: EmailQueryOptions): EmailMessage[] {
    return this.db.queryEmails(opts);
  }

  getEmailById(id: string): EmailMessage | null {
    return this.db.getEmailById(id);
  }

  async setEmailRead(id: string, isRead: boolean): Promise<boolean> {
    const email = this.db.getEmailById(id);
    if (!email) return false;

    this.db.setEmailRead(id, isRead);
    this.emit('event', { type: 'email_updated', id, isRead });

    // Sync read state back to Gmail in background
    void this.manager.markAsRead(email.accountId, email.uid, isRead).catch((err) => {
      console.error(`[SyncService] Failed to sync read flag to Gmail for ${id}:`, err);
    });

    return true;
  }

  async sendEmail(input: SendEmailInput): Promise<{ messageId: string }> {
    return this.manager.sendEmail(input);
  }

  async shutdown(): Promise<void> {
    await this.manager.stopAllWatchers();
    this.db.close();
  }
}
