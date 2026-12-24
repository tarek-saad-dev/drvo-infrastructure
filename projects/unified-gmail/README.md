# Unified Gmail — Personal Multi-Account Inbox

Self-hosted unified inbox that connects all your personal Gmail accounts via **IMAP (with real-time IMAP IDLE)** and **SMTP**, stores emails locally in **SQLite**, encrypts your App Passwords with **AES-256-GCM**, and serves a sleek password-protected Web UI.

## Quick Deploy on VPS (Docker)

1. Copy the project folder to your VPS.
2. Create `.env` from `.env.example`:
   ```bash
   cp .env.example .env
   ```
3. Generate `ENCRYPTION_KEY` and `SESSION_SECRET`:
   ```bash
   node -e "console.log('ENCRYPTION_KEY=' + require('crypto').randomBytes(32).toString('hex'))"
   node -e "console.log('SESSION_SECRET=' + require('crypto').randomBytes(32).toString('hex'))"
   ```
4. Edit `.env` and set:
   - `APP_PASSWORD` (your strong dashboard login password)
   - `ENCRYPTION_KEY` and `SESSION_SECRET`
   - `COOKIE_SECURE=true` (when using HTTPS)
5. Start the container:
   ```bash
   docker compose up -d --build
   ```
6. Put it behind HTTPS using **Caddy** (see `Caddyfile.example`) or **Nginx** proxying to `127.0.0.1:3000`.
7. Open your domain in the browser, sign in with `APP_PASSWORD`, click **+** next to **Accounts**, and add your Gmail accounts using their 16-character [Google App Passwords](https://myaccount.google.com/apppasswords).

## Run Without Docker (Node 22+)

```bash
npm ci
npm run build
npm start
```
