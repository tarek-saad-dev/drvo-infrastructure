# DRVO Instinct Bridge — text-only experimental prototype

This is a standalone process, not part of the existing DRVO WhatsApp service. It has no HTTP endpoint, tunnel, public listener, or database. It uses only outbound messaging connections. Do not add this to a production workflow until the deployment route and account permissions have been reviewed.

**Risk:** Instinct's terms restrict unauthorized automation, and WhatsApp restricts general personal assistant integrations. Unofficial clients may be blocked or suspended. Use only with authorization from the respective services and explicitly accepted account risk. Do not use a third-party Telegram account or a shared account. The Instinct account can access connected applications, so protect its session as a credential.

## Setup on an isolated Linux service user
- Use Node 22+ and a private server checkout, separate from existing applications.
- Run `npm ci --ignore-scripts --no-audit --no-fund` and `npm test`.
- Copy `.env.example` to `.env`; set permissions 0600. Fill in both international phone numbers (digits only), Telegram application credentials obtained at https://my.telegram.org/apps, and a private state directory. Never commit this file.
- Run `npm run setup` in a private interactive terminal, not CI or any recording service. Sign in to your own Telegram account privately. The WhatsApp pairing code is shown locally and entered using the designated bot account's Linked Devices. No codes or passwords should be sent through messaging or GitHub.
- Run `npm start` only after successful setup. An approved service manager can later supervise it with limited restart rate and bounded logs. No root service required.
- Test only with the permitted owner number. Send a short text; check that Instinct receives it and that the response appears on the bot's WhatsApp thread. Verify no message from a second account is delivered. Unlink the device in WhatsApp and revoke the Telegram session if necessary.

## Design limits
Live textual messages only. Messages from anyone other than the configured owner or Instinct peer are ignored. There is no historical import or durable replay. The bounded in-memory queue deduplicates events during one process lifetime. If a send is uncertain it does not automatically retry. Session data is stored privately, not chat content. Messages arriving while disconnected, long messages, attachment forwarding, edited Telegram responses, restarts, actual device linking and end-to-end delivery require live acceptance testing. The test suite uses simulated events rather than either live account.

## Private admin and shared account
The owner can add or remove authorized WhatsApp senders in the authenticated admin page. The primary number is permanent.

The admin page also shows the Messenger page credential and lets the owner replace a dead Page Access Token without losing the webhook verify token or the paired Messenger users. A read-only Graph probe runs once at startup and every 15 minutes, so an invalidated token shows as a visible warning instead of staying hidden until a message fails to send. Added senders share the same Instinct account and its connected capabilities; this is not a tenant boundary. A Telegram reply with a provider-supplied matching reply ID is delivered to its original sender; uncorrelated messages are delivered to the primary owner. No guessing from message text or last active sender. The admin credential is independent of account sessions, stored only as a hash.

## Voice notes
Authorized WhatsApp audio is uploaded fresh, never forwarded: an Ogg/Opus push-to-talk note goes out as a real Telegram voice note, any other audio (including a forwarded note that arrives as an audio file) goes out as a playable audio message with its own mime type, and an audio document is treated as audio rather than a generic file. Telegram voice notes travel the other way too: the Ogg/Opus stream is downloaded once and sent to the authorized WhatsApp number as a push-to-talk note, or as a document when the bytes are not Ogg/Opus. Maximum 16 MiB and 15 minutes each way; no permanent media storage, external transcription, or dependency changes. View-once media and unsupported formats are not forwarded.

A Telegram voice note carries no text, so it cannot carry the request tag. It is delivered only when it continues the exchange whose tagged reply was just delivered to one authorized number, and a newer request closes that window. Untagged voice notes with no such exchange are still dropped rather than guessed.

## Attachments
Normal images, MP4 videos and documents, with filenames and captions, are supported in both directions (32 MiB per attachment). Every upload is a fresh send of the downloaded bytes, so the receiving side gets a native photo, video, voice note or document and not a forward of his original message. Media transfers are serialized, bounded and not stored permanently. Telegram voice replies with known Ogg size are also supported. Protected/view-once or disappearing media are not transferred; unsupported formats may be sent as documents. Existing sender and reply routing is unchanged.
