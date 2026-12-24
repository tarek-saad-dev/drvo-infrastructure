import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { EmailMessage, StoredGmailAccount } from './types.js';

export interface StoredAccountRow extends StoredGmailAccount {
  lastUid: number;
  createdAt: number;
  unreadCount?: number;
  totalCount?: number;
}

export interface EmailQueryOptions {
  accountId?: string;
  q?: string;
  unreadOnly?: boolean;
  limit?: number;
  offset?: number;
}

export class AppDatabase {
  private readonly db: DatabaseSync;

  constructor(dbPath?: string) {
    const targetPath = dbPath ?? process.env.DB_PATH ?? path.resolve('data', 'unified-gmail.sqlite');
    fs.mkdirSync(path.dirname(targetPath), { recursive: true });
    this.db = new DatabaseSync(targetPath);
    this.db.exec('PRAGMA journal_mode = WAL;');
    this.db.exec('PRAGMA foreign_keys = ON;');
    this.migrate();
  }

  private migrate(): void {
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS accounts (
        id TEXT PRIMARY KEY,
        label TEXT NOT NULL,
        color TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE,
        encrypted_app_password TEXT NOT NULL,
        last_uid INTEGER NOT NULL DEFAULT 0,
        created_at INTEGER NOT NULL
      );

      CREATE TABLE IF NOT EXISTS emails (
        id TEXT PRIMARY KEY,
        account_id TEXT NOT NULL,
        uid INTEGER NOT NULL,
        message_id TEXT,
        in_reply_to TEXT,
        references_json TEXT,
        subject TEXT NOT NULL,
        from_json TEXT NOT NULL,
        to_json TEXT NOT NULL,
        cc_json TEXT NOT NULL,
        date_ms INTEGER NOT NULL,
        snippet TEXT NOT NULL,
        text_body TEXT,
        html_body TEXT,
        is_read INTEGER NOT NULL DEFAULT 0,
        is_starred INTEGER NOT NULL DEFAULT 0,
        attachments_json TEXT NOT NULL DEFAULT '[]',
        mailbox TEXT NOT NULL DEFAULT 'INBOX',
        FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
      );

      CREATE INDEX IF NOT EXISTS idx_emails_date ON emails(date_ms DESC);
      CREATE INDEX IF NOT EXISTS idx_emails_account_date ON emails(account_id, date_ms DESC);
      CREATE INDEX IF NOT EXISTS idx_emails_unread ON emails(is_read, date_ms DESC);
    `);
  }

  upsertAccount(account: StoredGmailAccount): void {
    const stmt = this.db.prepare(`
      INSERT INTO accounts (id, label, color, email, encrypted_app_password, last_uid, created_at)
      VALUES (?, ?, ?, ?, ?, 0, ?)
      ON CONFLICT(id) DO UPDATE SET
        label = excluded.label,
        color = excluded.color,
        email = excluded.email,
        encrypted_app_password = excluded.encrypted_app_password
    `);
    stmt.run(
      account.id,
      account.label,
      account.color,
      account.email,
      account.encryptedAppPassword,
      Date.now()
    );
  }

  listAccounts(): StoredAccountRow[] {
    const stmt = this.db.prepare(`
      SELECT
        a.id,
        a.label,
        a.color,
        a.email,
        a.encrypted_app_password AS encryptedAppPassword,
        a.last_uid AS lastUid,
        a.created_at AS createdAt,
        COUNT(e.id) AS totalCount,
        COALESCE(SUM(CASE WHEN e.is_read = 0 THEN 1 ELSE 0 END), 0) AS unreadCount
      FROM accounts a
      LEFT JOIN emails e ON e.account_id = a.id
      GROUP BY a.id
      ORDER BY a.created_at ASC
    `);
    const rows = stmt.all() as unknown as StoredAccountRow[];
    return rows.map((r) => ({
      ...r,
      lastUid: Number(r.lastUid ?? 0),
      createdAt: Number(r.createdAt ?? 0),
      totalCount: Number(r.totalCount ?? 0),
      unreadCount: Number(r.unreadCount ?? 0),
    }));
  }

  getAccountById(id: string): StoredAccountRow | null {
    const stmt = this.db.prepare(`
      SELECT
        id,
        label,
        color,
        email,
        encrypted_app_password AS encryptedAppPassword,
        last_uid AS lastUid,
        created_at AS createdAt
      FROM accounts
      WHERE id = ?
    `);
    const row = stmt.get(id) as unknown as StoredAccountRow | undefined;
    if (!row) return null;
    return {
      ...row,
      lastUid: Number(row.lastUid ?? 0),
      createdAt: Number(row.createdAt ?? 0),
    };
  }

  updateAccountLastUid(accountId: string, lastUid: number): void {
    const stmt = this.db.prepare(`
      UPDATE accounts SET last_uid = MAX(last_uid, ?) WHERE id = ?
    `);
    stmt.run(lastUid, accountId);
  }

  deleteAccount(id: string): boolean {
    const stmt = this.db.prepare(`DELETE FROM accounts WHERE id = ?`);
    const result = stmt.run(id);
    return Number(result.changes) > 0;
  }

  upsertEmails(messages: EmailMessage[]): void {
    if (messages.length === 0) return;

    const stmt = this.db.prepare(`
      INSERT INTO emails (
        id, account_id, uid, message_id, in_reply_to, references_json,
        subject, from_json, to_json, cc_json, date_ms, snippet,
        text_body, html_body, is_read, is_starred, attachments_json, mailbox
      ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
      ON CONFLICT(id) DO UPDATE SET
        subject = excluded.subject,
        snippet = excluded.snippet,
        is_read = excluded.is_read,
        is_starred = excluded.is_starred
    `);

    const maxUidByAccount = new Map<string, number>();

    this.db.exec('BEGIN');
    try {
      for (const m of messages) {
        stmt.run(
          m.id,
          m.accountId,
          m.uid,
          m.messageId ?? null,
          m.inReplyTo ?? null,
          m.references ? JSON.stringify(m.references) : null,
          m.subject,
          JSON.stringify(m.from),
          JSON.stringify(m.to),
          JSON.stringify(m.cc),
          m.date.getTime(),
          m.snippet,
          m.textBody ?? null,
          m.htmlBody ?? null,
          m.isRead ? 1 : 0,
          m.isStarred ? 1 : 0,
          JSON.stringify(m.attachments),
          m.mailbox
        );

        const prev = maxUidByAccount.get(m.accountId) ?? 0;
        if (m.uid > prev) maxUidByAccount.set(m.accountId, m.uid);
      }

      for (const [accId, maxUid] of maxUidByAccount.entries()) {
        this.updateAccountLastUid(accId, maxUid);
      }

      this.db.exec('COMMIT');
    } catch (err) {
      this.db.exec('ROLLBACK');
      throw err;
    }
  }

  queryEmails(opts: EmailQueryOptions = {}): EmailMessage[] {
    const where: string[] = [];
    const params: (string | number)[] = [];

    if (opts.accountId) {
      where.push('e.account_id = ?');
      params.push(opts.accountId);
    }
    if (opts.unreadOnly) {
      where.push('e.is_read = 0');
    }
    if (opts.q && opts.q.trim()) {
      const like = `%${opts.q.trim()}%`;
      where.push('(e.subject LIKE ? OR e.snippet LIKE ? OR e.from_json LIKE ? OR e.text_body LIKE ?)');
      params.push(like, like, like, like);
    }

    const whereClause = where.length > 0 ? `WHERE ${where.join(' AND ')}` : '';
    const limit = Math.min(Math.max(opts.limit ?? 50, 1), 200);
    const offset = Math.max(opts.offset ?? 0, 0);

    const sql = `
      SELECT
        e.*,
        a.email AS account_email,
        a.label AS account_label,
        a.color AS account_color
      FROM emails e
      JOIN accounts a ON a.id = e.account_id
      ${whereClause}
      ORDER BY e.date_ms DESC
      LIMIT ? OFFSET ?
    `;

    const stmt = this.db.prepare(sql);
    const rows = stmt.all(...params, limit, offset) as Record<string, unknown>[];
    return rows.map((row) => this.mapEmailRow(row, false));
  }

  getEmailById(id: string): EmailMessage | null {
    const stmt = this.db.prepare(`
      SELECT
        e.*,
        a.email AS account_email,
        a.label AS account_label,
        a.color AS account_color
      FROM emails e
      JOIN accounts a ON a.id = e.account_id
      WHERE e.id = ?
    `);
    const row = stmt.get(id) as Record<string, unknown> | undefined;
    if (!row) return null;
    return this.mapEmailRow(row, true);
  }

  setEmailRead(id: string, isRead: boolean): boolean {
    const stmt = this.db.prepare(`UPDATE emails SET is_read = ? WHERE id = ?`);
    const res = stmt.run(isRead ? 1 : 0, id);
    return Number(res.changes) > 0;
  }

  getSetting(key: string): string | null {
    const stmt = this.db.prepare(`SELECT value FROM settings WHERE key = ?`);
    const row = stmt.get(key) as { value?: string } | undefined;
    return row?.value ?? null;
  }

  setSetting(key: string, value: string): void {
    const stmt = this.db.prepare(`
      INSERT INTO settings (key, value) VALUES (?, ?)
      ON CONFLICT(key) DO UPDATE SET value = excluded.value
    `);
    stmt.run(key, value);
  }

  private mapEmailRow(row: Record<string, unknown>, includeBodies: boolean): EmailMessage {
    return {
      id: String(row.id),
      accountId: String(row.account_id),
      accountEmail: String(row.account_email),
      accountLabel: String(row.account_label),
      accountColor: String(row.account_color),
      uid: Number(row.uid),
      messageId: row.message_id ? String(row.message_id) : undefined,
      inReplyTo: row.in_reply_to ? String(row.in_reply_to) : undefined,
      references: row.references_json ? JSON.parse(String(row.references_json)) : undefined,
      subject: String(row.subject),
      from: JSON.parse(String(row.from_json || '[]')),
      to: JSON.parse(String(row.to_json || '[]')),
      cc: JSON.parse(String(row.cc_json || '[]')),
      date: new Date(Number(row.date_ms)),
      snippet: String(row.snippet || ''),
      textBody: includeBodies && row.text_body ? String(row.text_body) : undefined,
      htmlBody: includeBodies && row.html_body ? String(row.html_body) : undefined,
      isRead: Number(row.is_read) === 1,
      isStarred: Number(row.is_starred) === 1,
      attachments: JSON.parse(String(row.attachments_json || '[]')),
      mailbox: String(row.mailbox || 'INBOX'),
    };
  }

  close(): void {
    this.db.close();
  }
}
