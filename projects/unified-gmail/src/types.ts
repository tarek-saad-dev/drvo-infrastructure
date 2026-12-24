export interface GmailAccountConfig {
  /** Unique internal ID for this account (e.g., "work", "personal") */
  id: string;
  /** Display name shown in the UI (e.g., "Work", "Personal") */
  label: string;
  /** Accent color hex for UI badges (e.g., "#3b82f6") */
  color: string;
  /** Full Gmail address */
  email: string;
  /** Plaintext 16-character Gmail App Password (spaces allowed) */
  appPassword: string;
}

export interface StoredGmailAccount {
  id: string;
  label: string;
  color: string;
  email: string;
  /** AES-256-GCM encrypted App Password */
  encryptedAppPassword: string;
}

export interface EmailAddress {
  name?: string;
  address: string;
}

export interface EmailAttachmentMeta {
  filename: string;
  contentType: string;
  size: number;
  contentId?: string;
}

export interface EmailMessage {
  /** Unique composite ID: `${accountId}:${uid}` */
  id: string;
  accountId: string;
  accountEmail: string;
  accountLabel: string;
  accountColor: string;
  /** IMAP UID within the mailbox */
  uid: number;
  /** RFC822 Message-ID header (used for threading / replies) */
  messageId?: string;
  inReplyTo?: string;
  references?: string[];
  subject: string;
  from: EmailAddress[];
  to: EmailAddress[];
  cc: EmailAddress[];
  date: Date;
  snippet: string;
  textBody?: string;
  htmlBody?: string;
  isRead: boolean;
  isStarred: boolean;
  attachments: EmailAttachmentMeta[];
  mailbox: string;
}

export interface SendEmailInput {
  /** Which linked account to send from */
  accountId: string;
  to: string | string[];
  cc?: string | string[];
  bcc?: string | string[];
  subject: string;
  text?: string;
  html?: string;
  /** Optional Message-ID to reply to */
  inReplyTo?: string;
  references?: string[];
}

export interface ConnectionTestResult {
  accountId: string;
  email: string;
  imapOk: boolean;
  smtpOk: boolean;
  totalMessages?: number;
  unreadMessages?: number;
  error?: string;
}
