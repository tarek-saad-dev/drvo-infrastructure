const state = {
  accounts: [],
  emails: [],
  selectedAccountId: '',
  selectedEmailId: null,
  selectedEmail: null,
  unreadOnly: false,
  searchQuery: '',
  eventSource: null,
  replyContext: null,
  needsSetup: false,
};

const $ = (id) => document.getElementById(id);

function showToast(message, type = 'info') {
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = message;
  $('toast-container').appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function formatShortDate(iso) {
  const d = new Date(iso);
  const now = new Date();
  const isToday = d.toDateString() === now.toDateString();
  if (isToday) {
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

function formatAddresses(list = []) {
  return list.map((a) => (a.name ? `${a.name} <${a.address}>` : a.address)).join(', ');
}

function escapeHtml(str = '') {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

// --- Auth ---
async function checkAuth() {
  try {
    const { authenticated, needsSetup } = await api('api/auth/me');
    state.needsSetup = Boolean(needsSetup);
    if (authenticated) {
      showApp();
    } else {
      showLogin();
    }
  } catch {
    showLogin();
  }
}

function showLogin() {
  $('login-screen').classList.remove('hidden');
  $('app-shell').classList.add('hidden');
  if (state.needsSetup) {
    $('login-subtitle').textContent = 'First-Time Setup — Create your password';
    $('login-password-label').textContent = 'New Dashboard Password (min 8 chars)';
    $('login-password').placeholder = 'Choose a strong password';
    $('login-confirm-wrap').classList.remove('hidden');
    $('login-submit-btn').textContent = 'Set Password & Enter';
  } else {
    $('login-subtitle').textContent = 'Personal Multi-Account Inbox';
    $('login-password-label').textContent = 'Dashboard Password';
    $('login-password').placeholder = 'Enter your password';
    $('login-confirm-wrap').classList.add('hidden');
    $('login-submit-btn').textContent = 'Sign In';
  }
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
}

async function showApp() {
  $('login-screen').classList.add('hidden');
  $('app-shell').classList.remove('hidden');
  await refreshAccounts();
  await refreshEmails();
  connectSSE();
}

// --- Accounts ---
async function refreshAccounts() {
  const { accounts } = await api('api/accounts');
  state.accounts = accounts;
  renderAccounts();
}

function renderAccounts() {
  const totalUnread = state.accounts.reduce((sum, a) => sum + (a.unreadCount || 0), 0);
  const badgeAll = $('badge-all');
  badgeAll.textContent = String(totalUnread);
  badgeAll.classList.toggle('hidden', totalUnread === 0);

  $('nav-all').classList.toggle('active', state.selectedAccountId === '');

  const container = $('accounts-list');
  if (state.accounts.length === 0) {
    container.innerHTML = `<div style="padding:10px 6px;color:var(--muted);font-size:12px;">No Gmail accounts yet. Click + to connect one.</div>`;
    return;
  }

  container.innerHTML = state.accounts
    .map(
      (acc) => `
      <div class="nav-item ${state.selectedAccountId === acc.id ? 'active' : ''}" data-account="${escapeHtml(acc.id)}">
        <span class="nav-left">
          <span class="dot" style="background:${escapeHtml(acc.color)}"></span>
          <span class="nav-account-text">
            <span class="nav-account-label">${escapeHtml(acc.label)}</span>
            <span class="nav-account-email">${escapeHtml(acc.email)}</span>
          </span>
        </span>
        <span style="display:flex;align-items:center;gap:4px;">
          ${acc.unreadCount > 0 ? `<span class="badge">${acc.unreadCount}</span>` : ''}
          <button class="del-acc-btn" data-delete-account="${escapeHtml(acc.id)}" title="Disconnect">✕</button>
        </span>
      </div>
    `
    )
    .join('');

  container.querySelectorAll('.nav-item').forEach((el) => {
    el.addEventListener('click', (e) => {
      if (e.target.closest('.del-acc-btn')) return;
      state.selectedAccountId = el.getAttribute('data-account') || '';
      renderAccounts();
      refreshEmails();
    });
  });

  container.querySelectorAll('.del-acc-btn').forEach((btn) => {
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      const id = btn.getAttribute('data-delete-account');
      if (!confirm('Disconnect this Gmail account and remove its local cache?')) return;
      try {
        await api(`api/accounts/${encodeURIComponent(id)}`, { method: 'DELETE' });
        if (state.selectedAccountId === id) state.selectedAccountId = '';
        showToast('Account disconnected', 'success');
        await refreshAccounts();
        await refreshEmails();
      } catch (err) {
        showToast(err.message, 'error');
      }
    });
  });
}

// --- Emails ---
async function refreshEmails() {
  const params = new URLSearchParams();
  if (state.selectedAccountId) params.set('accountId', state.selectedAccountId);
  if (state.searchQuery.trim()) params.set('q', state.searchQuery.trim());
  if (state.unreadOnly) params.set('unreadOnly', 'true');
  params.set('limit', '80');

  const { emails } = await api(`api/emails?${params.toString()}`);
  state.emails = emails;
  renderEmailList();
}

function renderEmailList() {
  const list = $('email-list');
  if (state.emails.length === 0) {
    list.innerHTML = `<div style="padding:36px 20px;text-align:center;color:var(--muted);">No emails found.</div>`;
    return;
  }

  list.innerHTML = state.emails
    .map((m) => {
      const sender = m.from?.[0]?.name || m.from?.[0]?.address || 'Unknown';
      const active = state.selectedEmailId === m.id ? 'active' : '';
      const unread = !m.isRead ? 'unread' : '';
      return `
        <div class="email-item ${active} ${unread}" data-email-id="${escapeHtml(m.id)}">
          <div class="email-row-top">
            <span class="account-pill">
              <span class="dot" style="background:${escapeHtml(m.accountColor)}"></span>
              ${escapeHtml(m.accountLabel)}
            </span>
            <span class="email-date">${m.attachments?.length ? '📎 ' : ''}${formatShortDate(m.date)}</span>
          </div>
          <div class="email-sender" dir="auto">${escapeHtml(sender)}</div>
          <div class="email-subject" dir="auto">${escapeHtml(m.subject)}</div>
          <div class="email-snippet" dir="auto">${escapeHtml(m.snippet)}</div>
        </div>
      `;
    })
    .join('');

  list.querySelectorAll('.email-item').forEach((el) => {
    el.addEventListener('click', () => {
      const id = el.getAttribute('data-email-id');
      if (id) openEmail(id);
    });
  });
}

async function openEmail(id) {
  state.selectedEmailId = id;
  renderEmailList();

  try {
    const { email } = await api(`api/emails/${encodeURIComponent(id)}`);
    state.selectedEmail = email;

    // Update local read state in list
    const item = state.emails.find((e) => e.id === id);
    if (item && !item.isRead) {
      item.isRead = true;
      renderEmailList();
      refreshAccounts();
    }

    $('reader-empty').classList.add('hidden');
    $('reader-content').classList.remove('hidden');

    $('reader-account-pill').innerHTML = `
      <span class="dot" style="background:${escapeHtml(email.accountColor)}"></span>
      ${escapeHtml(email.accountLabel)} (${escapeHtml(email.accountEmail)})
    `;
    $('reader-subject').textContent = email.subject;
    $('reader-from').textContent = formatAddresses(email.from);
    $('reader-to').textContent = formatAddresses(email.to);
    $('reader-date').textContent = new Date(email.date).toLocaleString();
    $('btn-toggle-read').textContent = email.isRead ? 'Mark Unread' : 'Mark Read';

    const attBar = $('reader-attachments');
    if (email.attachments && email.attachments.length > 0) {
      attBar.classList.remove('hidden');
      attBar.innerHTML = email.attachments
        .map((a) => `<span class="attachment-chip">📎 ${escapeHtml(a.filename)} (${Math.max(1, Math.round(a.size / 1024))} KB)</span>`)
        .join('');
    } else {
      attBar.classList.add('hidden');
      attBar.innerHTML = '';
    }

    const iframe = $('reader-iframe');
    const pre = $('reader-text');
    if (email.htmlBody) {
      iframe.classList.remove('hidden');
      pre.classList.add('hidden');
      iframe.srcdoc = `<base target="_blank">${email.htmlBody}`;
    } else {
      iframe.classList.add('hidden');
      pre.classList.remove('hidden');
      pre.textContent = email.textBody || email.snippet || '(Empty message)';
    }
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// --- Real-time SSE ---
function connectSSE() {
  if (state.eventSource) state.eventSource.close();
  const es = new EventSource('api/events');
  state.eventSource = es;

  es.onopen = () => {
    $('live-dot').classList.add('online');
    $('live-label').textContent = 'Live Sync Active';
  };

  es.onerror = () => {
    $('live-dot').classList.remove('online');
    $('live-label').textContent = 'Reconnecting...';
  };

  es.onmessage = (evt) => {
    try {
      const data = JSON.parse(evt.data);
      if (data.type === 'new_emails') {
        showToast(`New email received (${data.count})`, 'success');
        refreshAccounts();
        refreshEmails();
      } else if (data.type === 'sync_complete' || data.type === 'accounts_changed' || data.type === 'email_updated') {
        refreshAccounts();
        refreshEmails();
      }
    } catch {
      // ignore
    }
  };
}

// --- Compose / Reply ---
function openComposeModal(replyEmail = null) {
  if (state.accounts.length === 0) {
    showToast('Connect at least one Gmail account first.', 'error');
    return;
  }

  state.replyContext = replyEmail;
  $('compose-error').classList.add('hidden');

  const select = $('compose-from');
  select.innerHTML = state.accounts
    .map((a) => `<option value="${escapeHtml(a.id)}">${escapeHtml(a.label)} (${escapeHtml(a.email)})</option>`)
    .join('');

  if (replyEmail) {
    $('compose-title').textContent = 'Reply';
    select.value = replyEmail.accountId;
    const replyTo = replyEmail.from?.[0]?.address || '';
    $('compose-to').value = replyTo;
    $('compose-subject').value = replyEmail.subject.startsWith('Re:')
      ? replyEmail.subject
      : `Re: ${replyEmail.subject}`;
    $('compose-body').value = '';
  } else {
    $('compose-title').textContent = 'New Email';
    if (state.selectedAccountId) select.value = state.selectedAccountId;
    $('compose-to').value = '';
    $('compose-subject').value = '';
    $('compose-body').value = '';
  }

  $('modal-compose').classList.remove('hidden');
}

// --- Event Wiring ---
$('login-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('login-error').classList.add('hidden');
  const password = $('login-password').value;
  try {
    if (state.needsSetup) {
      const confirmPass = $('login-password-confirm').value;
      if (password.length < 8) {
        throw new Error('Password must be at least 8 characters.');
      }
      if (password !== confirmPass) {
        throw new Error('Passwords do not match.');
      }
      await api('api/auth/setup', {
        method: 'POST',
        body: JSON.stringify({ password }),
      });
      state.needsSetup = false;
    } else {
      await api('api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ password }),
      });
    }
    $('login-password').value = '';
    $('login-password-confirm').value = '';
    await showApp();
  } catch (err) {
    $('login-error').textContent = err.message;
    $('login-error').classList.remove('hidden');
  }
});

$('btn-logout').addEventListener('click', async () => {
  await api('api/auth/logout', { method: 'POST' });
  showLogin();
});

$('nav-all').addEventListener('click', () => {
  state.selectedAccountId = '';
  renderAccounts();
  refreshEmails();
});

$('btn-add-account').addEventListener('click', () => {
  $('add-acc-error').classList.add('hidden');
  $('form-add-account').reset();
  $('modal-add-account').classList.remove('hidden');
});

$('form-add-account').addEventListener('submit', async (e) => {
  e.preventDefault();
  const btn = $('btn-save-account');
  btn.disabled = true;
  btn.textContent = 'Testing & Syncing...';
  $('add-acc-error').classList.add('hidden');

  try {
    const res = await api('api/accounts', {
      method: 'POST',
      body: JSON.stringify({
        label: $('acc-label').value,
        email: $('acc-email').value,
        appPassword: $('acc-password').value,
        color: $('acc-color').value,
      }),
    });
    $('modal-add-account').classList.add('hidden');
    showToast(`Connected ${res.account.email} (${res.syncedCount} emails synced)`, 'success');
    await refreshAccounts();
    await refreshEmails();
  } catch (err) {
    $('add-acc-error').textContent = err.message;
    $('add-acc-error').classList.remove('hidden');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Test & Connect';
  }
});

$('btn-compose').addEventListener('click', () => openComposeModal(null));
$('btn-reply').addEventListener('click', () => {
  if (state.selectedEmail) openComposeModal(state.selectedEmail);
});

$('form-compose').addEventListener('submit', async (e) => {
  e.preventDefault();
  const btn = $('btn-send-email');
  btn.disabled = true;
  btn.textContent = 'Sending...';
  $('compose-error').classList.add('hidden');

  try {
    const payload = {
      accountId: $('compose-from').value,
      to: $('compose-to').value,
      subject: $('compose-subject').value,
      text: $('compose-body').value,
    };
    if (state.replyContext?.messageId) {
      payload.inReplyTo = state.replyContext.messageId;
      payload.references = [
        ...(state.replyContext.references || []),
        state.replyContext.messageId,
      ];
    }

    await api('api/emails/send', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    $('modal-compose').classList.add('hidden');
    showToast('Email sent successfully', 'success');
  } catch (err) {
    $('compose-error').textContent = err.message;
    $('compose-error').classList.remove('hidden');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Send Email';
  }
});

$('btn-toggle-read').addEventListener('click', async () => {
  if (!state.selectedEmail) return;
  const nextRead = !state.selectedEmail.isRead;
  try {
    await api(`api/emails/${encodeURIComponent(state.selectedEmail.id)}/read`, {
      method: 'PATCH',
      body: JSON.stringify({ isRead: nextRead }),
    });
    state.selectedEmail.isRead = nextRead;
    $('btn-toggle-read').textContent = nextRead ? 'Mark Unread' : 'Mark Read';
    await refreshAccounts();
    await refreshEmails();
  } catch (err) {
    showToast(err.message, 'error');
  }
});

$('btn-unread-toggle').addEventListener('click', () => {
  state.unreadOnly = !state.unreadOnly;
  $('btn-unread-toggle').classList.toggle('active', state.unreadOnly);
  refreshEmails();
});

$('btn-sync').addEventListener('click', async () => {
  const btn = $('btn-sync');
  btn.disabled = true;
  btn.textContent = 'Syncing...';
  try {
    const res = await api('api/sync', { method: 'POST' });
    showToast(`Sync complete (${res.syncedCount} new)`, 'success');
    await refreshAccounts();
    await refreshEmails();
  } catch (err) {
    showToast(err.message, 'error');
  } finally {
    btn.disabled = false;
    btn.textContent = 'Sync';
  }
});

let searchTimer;
$('search-input').addEventListener('input', (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.searchQuery = e.target.value;
    refreshEmails();
  }, 250);
});

document.querySelectorAll('.close-modal').forEach((btn) => {
  btn.addEventListener('click', () => {
    const target = btn.getAttribute('data-close');
    if (target) $(target).classList.add('hidden');
  });
});

// Boot
checkAuth();
