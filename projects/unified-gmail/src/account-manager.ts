import { GmailClient, WatchHandle } from './gmail-client.js';
import {
  ConnectionTestResult,
  EmailMessage,
  GmailAccountConfig,
  SendEmailInput,
} from './types.js';

export class UnifiedAccountManager {
  private readonly clients = new Map<string, GmailClient>();
  private readonly watchers = new Map<string, WatchHandle>();

  constructor(accounts: GmailAccountConfig[] = []) {
    for (const acc of accounts) {
      this.addAccount(acc);
    }
  }

  addAccount(config: GmailAccountConfig): void {
    this.clients.set(config.id, new GmailClient(config));
  }

  async removeAccount(accountId: string): Promise<void> {
    const watcher = this.watchers.get(accountId);
    if (watcher) {
      await watcher.stop();
      this.watchers.delete(accountId);
    }
    this.clients.delete(accountId);
  }

  listAccounts(): Omit<GmailAccountConfig, 'appPassword'>[] {
    return Array.from(this.clients.values()).map(({ account }) => ({
      id: account.id,
      label: account.label,
      color: account.color,
      email: account.email,
    }));
  }

  private getClient(accountId: string): GmailClient {
    const client = this.clients.get(accountId);
    if (!client) {
      throw new Error(`Account "${accountId}" is not registered.`);
    }
    return client;
  }

  /**
   * Tests IMAP and SMTP connectivity for all registered accounts in parallel.
   */
  async testAllConnections(): Promise<ConnectionTestResult[]> {
    const tasks = Array.from(this.clients.values()).map((client) => client.testConnection());
    return Promise.all(tasks);
  }

  /**
   * Fetches recent emails from all accounts in parallel and merges them into
   * a single unified inbox sorted newest-first.
   */
  async fetchUnifiedInbox(limitPerAccount = 20): Promise<{
    emails: EmailMessage[];
    errors: { accountId: string; email: string; error: string }[];
  }> {
    const results = await Promise.allSettled(
      Array.from(this.clients.values()).map(async (client) => ({
        account: client.account,
        emails: await client.fetchRecentEmails(limitPerAccount),
      }))
    );

    const emails: EmailMessage[] = [];
    const errors: { accountId: string; email: string; error: string }[] = [];

    const clientsArr = Array.from(this.clients.values());
    results.forEach((res, idx) => {
      if (res.status === 'fulfilled') {
        emails.push(...res.value.emails);
      } else {
        const acc = clientsArr[idx].account;
        errors.push({
          accountId: acc.id,
          email: acc.email,
          error: res.reason instanceof Error ? res.reason.message : String(res.reason),
        });
      }
    });

    emails.sort((a, b) => b.date.getTime() - a.date.getTime());
    return { emails, errors };
  }

  /**
   * Starts real-time IMAP IDLE listeners across all accounts.
   */
  watchAll(
    onNewEmails: (emails: EmailMessage[]) => void | Promise<void>,
    onError?: (accountId: string, err: Error) => void
  ): void {
    for (const [id, client] of this.clients.entries()) {
      if (this.watchers.has(id)) continue;
      const handle = client.startWatching(
        onNewEmails,
        (err) => onError?.(id, err)
      );
      this.watchers.set(id, handle);
    }
  }

  /**
   * Stops all active real-time IMAP IDLE listeners.
   */
  async stopAllWatchers(): Promise<void> {
    await Promise.all(Array.from(this.watchers.values()).map((w) => w.stop()));
    this.watchers.clear();
  }

  /**
   * Marks an email as read/unread in its originating Gmail account.
   */
  async markAsRead(accountId: string, uid: number, isRead = true): Promise<void> {
    await this.getClient(accountId).markAsRead(uid, isRead);
  }

  /**
   * Sends or replies to an email using the specified account.
   */
  async sendEmail(input: SendEmailInput): Promise<{ messageId: string }> {
    const { accountId, ...rest } = input;
    return this.getClient(accountId).sendEmail(rest);
  }
}
