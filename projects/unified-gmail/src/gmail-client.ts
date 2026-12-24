import { ImapFlow, FetchMessageObject } from 'imapflow';
import { simpleParser, AddressObject } from 'mailparser';
import nodemailer, { Transporter } from 'nodemailer';
import { normalizeAppPassword } from './crypto.js';
import {
  ConnectionTestResult,
  EmailAddress,
  EmailMessage,
  GmailAccountConfig,
  SendEmailInput,
} from './types.js';

const GMAIL_IMAP_HOST = 'imap.gmail.com';
const GMAIL_IMAP_PORT = 993;
const GMAIL_SMTP_HOST = 'smtp.gmail.com';
const GMAIL_SMTP_PORT = 465;

function parseAddresses(addr?: AddressObject | AddressObject[]): EmailAddress[] {
  if (!addr) return [];
  const list = Array.isArray(addr) ? addr : [addr];
  const result: EmailAddress[] = [];
  for (const item of list) {
    for (const v of item.value ?? []) {
      if (v.address) {
        result.push({ name: v.name || undefined, address: v.address });
      }
    }
  }
  return result;
}

function makeSnippet(text?: string, html?: string): string {
  const source =
    text?.trim() ||
    html
      ?.replace(/<style[\s\S]*?<\/style>/gi, ' ')
      .replace(/<script[\s\S]*?<\/script>/gi, ' ')
      .replace(/<[^>]+>/g, ' ') ||
    '';
  return source.replace(/\s+/g, ' ').trim().slice(0, 180);
}

export interface WatchHandle {
  stop: () => Promise<void>;
}

export class GmailClient {
  public readonly account: GmailAccountConfig;
  private readonly normalizedPass: string;
  private smtpTransporter: Transporter | null = null;

  constructor(account: GmailAccountConfig) {
    this.account = account;
    this.normalizedPass = normalizeAppPassword(account.appPassword);
  }

  private createImapClient(): ImapFlow {
    return new ImapFlow({
      host: GMAIL_IMAP_HOST,
      port: GMAIL_IMAP_PORT,
      secure: true,
      auth: {
        user: this.account.email,
        pass: this.normalizedPass,
      },
      logger: false,
    });
  }

  private getSmtpTransporter(): Transporter {
    if (!this.smtpTransporter) {
      this.smtpTransporter = nodemailer.createTransport({
        host: GMAIL_SMTP_HOST,
        port: GMAIL_SMTP_PORT,
        secure: true,
        auth: {
          user: this.account.email,
          pass: this.normalizedPass,
        },
      });
    }
    return this.smtpTransporter;
  }

  /**
   * Verifies both IMAP (receiving) and SMTP (sending) credentials for this Gmail account.
   */
  async testConnection(): Promise<ConnectionTestResult> {
    let imapOk = false;
    let smtpOk = false;
    let totalMessages: number | undefined;
    let unreadMessages: number | undefined;
    const errors: string[] = [];

    // 1. Test IMAP
    const imap = this.createImapClient();
    try {
      await imap.connect();
      const status = await imap.status('INBOX', { messages: true, unseen: true });
      if (status) {
        totalMessages = status.messages;
        unreadMessages = status.unseen;
      }
      imapOk = true;
    } catch (err) {
      errors.push(`IMAP: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      await imap.logout().catch(() => {});
    }

    // 2. Test SMTP
    try {
      await this.getSmtpTransporter().verify();
      smtpOk = true;
    } catch (err) {
      errors.push(`SMTP: ${err instanceof Error ? err.message : String(err)}`);
    }

    return {
      accountId: this.account.id,
      email: this.account.email,
      imapOk,
      smtpOk,
      totalMessages,
      unreadMessages,
      error: errors.length > 0 ? errors.join(' | ') : undefined,
    };
  }

  /**
   * Converts a raw ImapFlow fetched message into a normalized EmailMessage.
   */
  private async toEmailMessage(
    msg: FetchMessageObject,
    mailbox: string
  ): Promise<EmailMessage> {
    const parsed = msg.source ? await simpleParser(msg.source) : null;
    const flags = msg.flags ?? new Set<string>();

    const textBody = parsed?.text || undefined;
    const htmlBody = typeof parsed?.html === 'string' ? parsed.html : undefined;
    const refs = parsed?.references;
    const references = Array.isArray(refs) ? refs : refs ? [refs] : undefined;

    return {
      id: `${this.account.id}:${msg.uid}`,
      accountId: this.account.id,
      accountEmail: this.account.email,
      accountLabel: this.account.label,
      accountColor: this.account.color,
      uid: msg.uid,
      messageId: parsed?.messageId || msg.envelope?.messageId || undefined,
      inReplyTo: parsed?.inReplyTo || undefined,
      references,
      subject: parsed?.subject || msg.envelope?.subject || '(No Subject)',
      from: parseAddresses(parsed?.from),
      to: parseAddresses(parsed?.to),
      cc: parseAddresses(parsed?.cc),
      date: parsed?.date
        ? parsed.date
        : msg.envelope?.date
          ? new Date(msg.envelope.date)
          : new Date(),
      snippet: makeSnippet(textBody, htmlBody),
      textBody,
      htmlBody,
      isRead: flags.has('\\Seen'),
      isStarred: flags.has('\\Flagged'),
      attachments: (parsed?.attachments ?? []).map((att) => ({
        filename: att.filename || 'attachment',
        contentType: att.contentType,
        size: att.size,
        contentId: att.cid || undefined,
      })),
      mailbox,
    };
  }

  /**
   * Fetches the most recent `limit` emails from the given mailbox (default: INBOX).
   */
  async fetchRecentEmails(limit = 20, mailbox = 'INBOX'): Promise<EmailMessage[]> {
    const imap = this.createImapClient();
    await imap.connect();

    const messages: EmailMessage[] = [];
    const lock = await imap.getMailboxLock(mailbox);
    try {
      const total = imap.mailbox && typeof imap.mailbox !== 'boolean' ? imap.mailbox.exists : 0;
      if (total === 0) return [];

      const startSeq = Math.max(1, total - limit + 1);
      const range = `${startSeq}:${total}`;

      for await (const msg of imap.fetch(range, {
        uid: true,
        flags: true,
        envelope: true,
        source: true,
      })) {
        messages.push(await this.toEmailMessage(msg, mailbox));
      }
    } finally {
      lock.release();
      await imap.logout().catch(() => {});
    }

    return messages.sort((a, b) => b.date.getTime() - a.date.getTime());
  }

  /**
   * Fetches only new emails with UID strictly greater than `lastUid`.
   */
  async fetchEmailsSinceUid(lastUid: number, mailbox = 'INBOX'): Promise<EmailMessage[]> {
    const imap = this.createImapClient();
    await imap.connect();

    const messages: EmailMessage[] = [];
    const lock = await imap.getMailboxLock(mailbox);
    try {
      const uidRange = `${lastUid + 1}:*`;
      for await (const msg of imap.fetch(
        uidRange,
        { uid: true, flags: true, envelope: true, source: true },
        { uid: true }
      )) {
        if (msg.uid > lastUid) {
          messages.push(await this.toEmailMessage(msg, mailbox));
        }
      }
    } finally {
      lock.release();
      await imap.logout().catch(() => {});
    }

    return messages.sort((a, b) => b.date.getTime() - a.date.getTime());
  }

  /**
   * Marks an email as read or unread on Gmail so state stays synced.
   */
  async markAsRead(uid: number, isRead = true, mailbox = 'INBOX'): Promise<void> {
    const imap = this.createImapClient();
    await imap.connect();
    const lock = await imap.getMailboxLock(mailbox);
    try {
      if (isRead) {
        await imap.messageFlagsAdd({ uid: `${uid}` }, ['\\Seen'], { uid: true });
      } else {
        await imap.messageFlagsRemove({ uid: `${uid}` }, ['\\Seen'], { uid: true });
      }
    } finally {
      lock.release();
      await imap.logout().catch(() => {});
    }
  }

  /**
   * Sends an email or reply from this Gmail account via SMTP.
   */
  async sendEmail(input: Omit<SendEmailInput, 'accountId'>): Promise<{ messageId: string }> {
    const info = await this.getSmtpTransporter().sendMail({
      from: `"${this.account.label}" <${this.account.email}>`,
      to: input.to,
      cc: input.cc,
      bcc: input.bcc,
      subject: input.subject,
      text: input.text,
      html: input.html,
      inReplyTo: input.inReplyTo,
      references: input.references,
    });
    return { messageId: info.messageId };
  }

  /**
   * Watches the mailbox in real time using IMAP IDLE.
   * Automatically reconnects on network drops.
   */
  startWatching(
    onNewEmails: (emails: EmailMessage[]) => void | Promise<void>,
    onError?: (err: Error) => void,
    mailbox = 'INBOX'
  ): WatchHandle {
    let stopped = false;
    let activeClient: ImapFlow | null = null;
    let lastUid = 0;
    let reconnectDelayMs = 3000;

    const runLoop = async () => {
      while (!stopped) {
        const imap = this.createImapClient();
        activeClient = imap;

        imap.on('error', (err) => {
          if (!stopped && onError) {
            onError(err instanceof Error ? err : new Error(String(err)));
          }
        });

        try {
          await imap.connect();
          reconnectDelayMs = 3000; // reset backoff on healthy connect

          const lock = await imap.getMailboxLock(mailbox);
          try {
            // Initialize high-water UID so we only emit newly arriving emails
            if (lastUid === 0 && imap.mailbox && typeof imap.mailbox !== 'boolean') {
              lastUid = Math.max(0, (imap.mailbox.uidNext ?? 1) - 1);
            }

            imap.on('exists', async () => {
              if (stopped) return;
              try {
                // Fetch any new messages with UID > lastUid using a short-lived fetch
                const fresh = await this.fetchEmailsSinceUid(lastUid, mailbox);
                if (fresh.length > 0) {
                  lastUid = Math.max(lastUid, ...fresh.map((m) => m.uid));
                  await onNewEmails(fresh);
                }
              } catch (err) {
                if (onError) onError(err instanceof Error ? err : new Error(String(err)));
              }
            });

            // Keep the connection alive in IDLE until closed or stopped
            await new Promise<void>((resolve) => {
              imap.once('close', () => resolve());
            });
          } finally {
            lock.release();
          }
        } catch (err) {
          if (!stopped && onError) {
            onError(err instanceof Error ? err : new Error(String(err)));
          }
        } finally {
          await imap.logout().catch(() => {});
          activeClient = null;
        }

        if (!stopped) {
          await new Promise((r) => setTimeout(r, reconnectDelayMs));
          reconnectDelayMs = Math.min(reconnectDelayMs * 2, 60000);
        }
      }
    };

    void runLoop();

    return {
      stop: async () => {
        stopped = true;
        if (activeClient) {
          activeClient.close();
          activeClient = null;
        }
      },
    };
  }
}
