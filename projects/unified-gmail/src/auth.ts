import crypto from 'node:crypto';
import type { NextFunction, Request, Response } from 'express';
import type { AppDatabase } from './db.js';

const COOKIE_NAME = 'ug_session';
const SESSION_TTL_MS = 1000 * 60 * 60 * 24 * 14; // 14 days
const PASSWORD_HASH_KEY = 'app_password_hash';

function getSessionSecret(): string {
  const secret = process.env.SESSION_SECRET || process.env.ENCRYPTION_KEY;
  if (!secret || secret.length < 16) {
    throw new Error('SESSION_SECRET (or ENCRYPTION_KEY) must be set in .env.');
  }
  return secret;
}

export function hashPassword(password: string): string {
  const salt = crypto.randomBytes(16).toString('hex');
  const derived = crypto.scryptSync(password, salt, 64).toString('hex');
  return `${salt}:${derived}`;
}

export function verifyPasswordHash(password: string, stored: string): boolean {
  const parts = stored.split(':');
  if (parts.length !== 2) return false;
  const [salt, expectedHex] = parts;
  const derived = crypto.scryptSync(password, salt, 64);
  const expected = Buffer.from(expectedHex, 'hex');
  if (derived.length !== expected.length) return false;
  return crypto.timingSafeEqual(derived, expected);
}

export function isPasswordConfigured(db: AppDatabase): boolean {
  if (process.env.APP_PASSWORD && process.env.APP_PASSWORD.trim().length >= 4) {
    return true;
  }
  return Boolean(db.getSetting(PASSWORD_HASH_KEY));
}

export function setupInitialPassword(db: AppDatabase, password: string): void {
  if (isPasswordConfigured(db)) {
    throw new Error('Password is already configured.');
  }
  if (password.length < 8) {
    throw new Error('Password must be at least 8 characters long.');
  }
  db.setSetting(PASSWORD_HASH_KEY, hashPassword(password));
}

export function verifyAppPassword(db: AppDatabase, candidate: string): boolean {
  const envPass = process.env.APP_PASSWORD;
  if (envPass && envPass.trim().length >= 4) {
    const a = Buffer.from(candidate, 'utf8');
    const b = Buffer.from(envPass, 'utf8');
    if (a.length !== b.length) return false;
    return crypto.timingSafeEqual(a, b);
  }
  const storedHash = db.getSetting(PASSWORD_HASH_KEY);
  if (!storedHash) return false;
  return verifyPasswordHash(candidate, storedHash);
}

function signPayload(payloadB64: string): string {
  return crypto
    .createHmac('sha256', getSessionSecret())
    .update(payloadB64)
    .digest('base64url');
}

export function createSessionToken(): string {
  const payload = JSON.stringify({
    iat: Date.now(),
    exp: Date.now() + SESSION_TTL_MS,
    nonce: crypto.randomBytes(12).toString('hex'),
  });
  const payloadB64 = Buffer.from(payload, 'utf8').toString('base64url');
  const sig = signPayload(payloadB64);
  return `${payloadB64}.${sig}`;
}

export function verifySessionToken(token?: string): boolean {
  if (!token || typeof token !== 'string') return false;
  const parts = token.split('.');
  if (parts.length !== 2) return false;

  const [payloadB64, sig] = parts;
  const expectedSig = signPayload(payloadB64);

  const a = Buffer.from(sig, 'utf8');
  const b = Buffer.from(expectedSig, 'utf8');
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return false;

  try {
    const parsed = JSON.parse(Buffer.from(payloadB64, 'base64url').toString('utf8'));
    return typeof parsed.exp === 'number' && parsed.exp > Date.now();
  } catch {
    return false;
  }
}

export function setSessionCookie(res: Response): void {
  const token = createSessionToken();
  const isSecure = process.env.COOKIE_SECURE === 'true';
  res.cookie(COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: 'lax',
    secure: isSecure,
    maxAge: SESSION_TTL_MS,
    path: '/',
  });
}

export function clearSessionCookie(res: Response): void {
  res.clearCookie(COOKIE_NAME, { path: '/' });
}

export function isAuthenticated(req: Request): boolean {
  const token = req.cookies?.[COOKIE_NAME];
  return verifySessionToken(token);
}

export function requireAuth(req: Request, res: Response, next: NextFunction): void {
  if (!isAuthenticated(req)) {
    res.status(401).json({ error: 'Unauthorized' });
    return;
  }
  next();
}
