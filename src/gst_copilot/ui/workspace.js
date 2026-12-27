/* GST Copilot: multi-user firm workspace (M7, ADR 0030).
 *
 * Loaded before app.js. It:
 *  - signs people in (or creates a firm account). The session lives in an HttpOnly
 *    cookie the page cannot read (M10, ADR 0034); localStorage only remembers that we
 *    are signed in,
 *  - wraps window.fetch so every change carries the CSRF token, and tool calls
 *    (/ask, /reconcile, /check-invoice) carry the selected client,
 *  - renders the Dashboard, Tasks, Clients, Team and Activity tabs.
 */
(function () {
  'use strict';

  const TOKEN_KEY = 'gstc_token';
  const CLIENT_KEY = 'gstc_client';
  const TOOL_PATHS = ['/ask', '/ask/stream', '/reconcile', '/returns/outward', '/check-invoice', '/check-invoice/upload'];
  const STATUS_LABEL = { todo: 'To do', in_progress: 'In progress', review: 'In review', done: 'Done' };
  const STATUS_BADGE = { todo: 'badge-gray', in_progress: 'badge-indigo', review: 'badge-amber', done: 'badge-green' };
  const KIND_LABEL = {
    gstr1: 'GSTR-1', gstr3b: 'GSTR-3B', gstr9: 'GSTR-9', itc_recon: 'ITC recon',
    invoice_review: 'Invoice review', notice: 'Notice', other: 'Other',
  };
  const ROLE_LABEL = { owner: 'Owner', admin: 'Admin', manager: 'Manager', staff: 'Staff' };

  const ws = {
    config: null,
    me: null,
    users: [],
    clients: [],
  };

  // ---------------------------------------------------------------- helpers

  function h(value) {
    if (value === null || value === undefined) return '';
    return String(value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function fmtDate(iso) {
    if (!iso) return '-';
    const d = new Date(iso.length === 10 ? iso + 'T00:00:00' : iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
  }

  function fmtWhen(iso) {
    if (!iso) return '';
    const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z');
    const mins = Math.round((Date.now() - d.getTime()) / 60000);
    if (mins < 1) return 'just now';
    if (mins < 60) return `${mins} min ago`;
    if (mins < 1440) return `${Math.round(mins / 60)} h ago`;
    return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
  }

  function initials(name) {
    return (name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join('');
  }

  // "1" while signed in. The session itself is in the HttpOnly cookie.
  function token() { return localStorage.getItem(TOKEN_KEY) === '1' ? '1' : null; }
  function markSignedIn() { localStorage.setItem(TOKEN_KEY, '1'); }
  function csrfToken() {
    const m = document.cookie.match(/(?:^|;\s*)gstc_csrf=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }
  function can(perm) { return !!(ws.me && ws.me.permissions[perm]); }
  function userName(id) {
    const u = ws.users.find((x) => x.id === id);
    return u ? u.full_name : '';
  }

  function toast(message, kind) {
    let el = document.getElementById('ws-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'ws-toast';
      el.className = 'ws-toast';
      el.setAttribute('role', 'status');
      document.body.appendChild(el);
    }
    el.textContent = message;
    el.className = `ws-toast show ${kind === 'error' ? 'ws-toast-error' : ''}`;
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove('show'), 3500);
  }

  async function api(path, opts = {}) {
    const init = { method: opts.method || 'GET', headers: {} };
    if (opts.json !== undefined) {
      init.headers['content-type'] = 'application/json';
      init.body = JSON.stringify(opts.json);
    } else if (opts.body) {
      init.body = opts.body;
    }
    const res = await fetch(path, init);
    if (res.status === 204) return null;
    let data = null;
    try { data = await res.json(); } catch (_) { data = null; }
    if (!res.ok) {
      let detail = data && data.detail;
      if (Array.isArray(detail)) {
        detail = detail.map((d) => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join('; ');
      }
      const err = new Error(detail || `Request failed (${res.status})`);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // ------------------------------------------------- fetch: token + client

  const rawFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    let url = typeof input === 'string' ? input : input.url;
    const sameOrigin = url.startsWith('/');
    if (!sameOrigin) return rawFetch(input, init);
    init = Object.assign({}, init || {});
    const headers = new Headers(init.headers || (typeof input !== 'string' ? input.headers : undefined));
    const t = token();
    const method = (init.method || (typeof input !== 'string' && input.method) || 'GET').toUpperCase();
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method) && csrfToken()) headers.set('X-CSRF-Token', csrfToken());
    init.headers = headers;
    init.credentials = 'same-origin';

    const path = url.split('?')[0];
    const clientId = localStorage.getItem(CLIENT_KEY);
    if (t && clientId && TOOL_PATHS.includes(path)) {
      if (path.startsWith('/ask') && typeof init.body === 'string') {
        try {
          const body = JSON.parse(init.body);
          body.client_id = Number(clientId);
          init.body = JSON.stringify(body);
        } catch (_) { /* not JSON: leave it */ }
      } else if (!path.startsWith('/ask')) {
        url += (url.includes('?') ? '&' : '?') + `client_id=${encodeURIComponent(clientId)}`;
      }
    }
    const res = await rawFetch(url, init);
    if (res.status === 401 && !path.startsWith('/auth/login') && !path.startsWith('/auth/password') && !path.startsWith('/auth/2fa')) {
      if (t) {
        localStorage.removeItem(TOKEN_KEY);
        showAuth('Your session ended. Please sign in again.');
      } else if (ws.config && ws.config.auth_required) {
        showAuth();
      }
    }
    return res;
  };

  // ------------------------------------------------------------ auth screen

  function showAuth(message) {
    document.getElementById('auth-screen').classList.remove('hidden');
    const err = document.getElementById('auth-error');
    if (message) { err.textContent = message; err.classList.remove('hidden'); } else { err.classList.add('hidden'); }
  }

  function hideAuth() { document.getElementById('auth-screen').classList.add('hidden'); }

  const SSO_ERRORS = {
    cancelled: 'Sign-in was cancelled.',
    expired: 'That sign-in took too long or was started in another tab. Try again.',
    failed: 'Could not complete the sign-in. Try again, or use your email and password.',
    unverified: 'That account did not give a verified email address. Use your email and password, or ask your admin.',
    'no-account': 'No one with that email address is on a firm here. Ask your firm\'s admin to add you first.',
    'other-account': 'Your account is already linked to a different account at that provider. Use that one, or your email and password.',
    deactivated: 'This account is deactivated.',
    locked: 'Too many failed sign-ins. Try again later or ask your admin to reset your password.',
  };

  const AUTH_TITLES = {
    login: ['Welcome back', 'Sign in to your firm\'s workspace.'],
    signup: ['Register your firm', 'You will be the account owner and can then add your team and clients.'],
    forgot: ['Reset your password', 'We will email you a link to choose a new one.'],
    setpw: ['Choose your password', 'Set a password to finish signing in.'],
    mfa: ['Two-step verification', 'Enter the code from your authenticator app.'],
  };

  function setAuthMode(mode) {
    const [title, sub] = AUTH_TITLES[mode] || AUTH_TITLES.login;
    document.getElementById('auth-heading').textContent = title;
    document.getElementById('auth-sub').textContent = sub;
    document.querySelectorAll('.auth-switch-btn').forEach((b) => b.classList.toggle('active', b.dataset.authMode === mode));
    document.querySelector('.auth-switch').classList.toggle('hidden', mode === 'setpw' || mode === 'forgot' || mode === 'mfa');
    ['login', 'signup', 'forgot', 'setpw', 'mfa'].forEach((m) =>
      document.getElementById(`${m}-form`).classList.toggle('hidden', mode !== m));
    document.getElementById('auth-error').classList.add('hidden');
    document.getElementById('auth-info').classList.add('hidden');
  }

  function authInfo(message) {
    const el = document.getElementById('auth-info');
    el.textContent = message;
    el.classList.remove('hidden');
  }

  function bindAuth() {
    document.querySelectorAll('.auth-switch-btn').forEach((b) => b.addEventListener('click', () => setAuthMode(b.dataset.authMode)));
    document.getElementById('auth-forgot-link').addEventListener('click', () => setAuthMode('forgot'));
    document.querySelectorAll('[data-pw-toggle]').forEach((b) => b.addEventListener('click', () => {
      const input = b.parentElement.querySelector('input');
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      b.setAttribute('aria-pressed', String(show));
      b.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      b.title = show ? 'Hide password' : 'Show password';
    }));
    document.getElementById('auth-close').addEventListener('click', hideAuth);
    document.querySelectorAll('[data-auth-back]').forEach((b) => b.addEventListener('click', () => setAuthMode('login')));

    document.getElementById('forgot-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        await api('/auth/forgot', { method: 'POST', json: { email: document.getElementById('forgot-email').value } });
        setAuthMode('login');
        authInfo('If that email has an account, a link to choose a new password is on its way. It works for a short time, once.');
      } catch (err) {
        showAuth(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById('setpw-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const data = await api('/auth/set-password', {
          method: 'POST',
          json: { token: ws.setpwToken, new_password: document.getElementById('setpw-password').value },
        });
        ws.setpwToken = null;
        history.replaceState(null, '', window.location.pathname + window.location.search);
        markSignedIn();
        setAuthMode('login');
        await start();
        toast('Password set. Welcome!');
      } catch (err) {
        showAuth(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById('login-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const data = await api('/auth/login', {
          method: 'POST',
          json: { email: document.getElementById('login-email').value, password: document.getElementById('login-password').value },
        });
        document.getElementById('login-password').value = '';
        if (data.mfa_required) {
          ws.mfaToken = data.mfa_token;
          setAuthMode('mfa');
          document.getElementById('mfa-code').focus();
          return;
        }
        markSignedIn();
        await start();
      } catch (err) {
        showAuth(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById('mfa-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        await api('/auth/login/2fa', {
          method: 'POST',
          json: { mfa_token: ws.mfaToken, code: document.getElementById('mfa-code').value.trim() },
        });
        ws.mfaToken = null;
        document.getElementById('mfa-code').value = '';
        setAuthMode('login');
        markSignedIn();
        await start();
      } catch (err) {
        showAuth(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById('signup-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type=submit]');
      btn.disabled = true;
      try {
        const data = await api('/auth/signup', {
          method: 'POST',
          json: {
            firm_name: document.getElementById('signup-firm').value,
            firm_gstin: document.getElementById('signup-firm-gstin').value || null,
            full_name: document.getElementById('signup-name').value,
            email: document.getElementById('signup-email').value,
            password: document.getElementById('signup-password').value,
          },
        });
        markSignedIn();
        await start();
        toast('Firm created. Add your team from the Team tab.');
      } catch (err) {
        showAuth(err.message);
      } finally {
        btn.disabled = false;
      }
    });

    const menuBtn = document.getElementById('user-menu-btn');
    const dropdown = document.getElementById('user-dropdown');
    menuBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const open = dropdown.classList.toggle('hidden') === false;
      menuBtn.setAttribute('aria-expanded', String(open));
    });
    document.addEventListener('click', () => dropdown.classList.add('hidden'));

    document.getElementById('btn-logout').addEventListener('click', () => signOut());
    document.getElementById('btn-logout-all').addEventListener('click', async () => {
      try { await api('/auth/logout-all', { method: 'POST' }); } catch (_) { /* signing out anyway */ }
      signOut();
    });
    document.getElementById('btn-change-password').addEventListener('click', () => openPasswordDrawer(false));
    document.getElementById('btn-two-factor').addEventListener('click', () => openTwoFactorDrawer(false));
    document.getElementById('btn-reminders').addEventListener('click', async () => {
      try {
        ws.me.user = await api('/auth/me', { method: 'PATCH', json: { email_reminders: !ws.me.user.email_reminders } });
        renderReminderToggle();
        toast(ws.me.user.email_reminders ? 'You will get a daily email about due tasks.' : 'Daily due-date email turned off.');
      } catch (err) { toast(err.message, 'error'); }
    });

    document.getElementById('client-context-select').addEventListener('change', (e) => {
      if (e.target.value) localStorage.setItem(CLIENT_KEY, e.target.value);
      else localStorage.removeItem(CLIENT_KEY);
      const c = ws.clients.find((x) => String(x.id) === e.target.value);
      toast(c ? `Tool results will be filed under ${c.name}.` : 'No client selected for tool results.');
    });
  }

  function renderReminderToggle() {
    const btn = document.getElementById('btn-reminders');
    btn.classList.toggle('hidden', !(ws.config && ws.config.email_enabled));
    btn.textContent = `Daily due-date email: ${ws.me.user.email_reminders ? 'on' : 'off'}`;
  }

  async function signOut() {
    try { await rawFetch('/auth/logout', { method: 'POST', credentials: 'same-origin' }); } catch (_) { /* reload anyway */ }
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(CLIENT_KEY);
    window.location.reload();
  }

  function openPasswordDrawer(forced) {
    openDrawer('Change password', forced ? 'REQUIRED' : 'ACCOUNT', `
      ${forced ? '<div class="alert alert-warning">You signed in with a one-time password. Choose your own to continue.</div>' : ''}
      <form id="pw-form" class="ws-form">
        <div class="form-group"><label for="pw-current">Current password</label>
          <input type="password" id="pw-current" class="text-input" required autocomplete="current-password"></div>
        <div class="form-group"><label for="pw-new">New password (10+ characters, letters and numbers)</label>
          <input type="password" id="pw-new" class="text-input" required minlength="10" autocomplete="new-password"></div>
        <div id="pw-error" class="alert alert-error hidden"></div>
        <button type="submit" class="btn btn-primary">Save password</button>
      </form>`);
    document.getElementById('pw-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const data = await api('/auth/password', {
          method: 'POST',
          json: { current_password: document.getElementById('pw-current').value, new_password: document.getElementById('pw-new').value },
        });
        markSignedIn();
        ws.me.user = data.user;
        closeDrawer();
        toast('Password changed. Other devices were signed out.');
        if (ws.me.must_enroll_2fa) await start();
      } catch (err) {
        const el = document.getElementById('pw-error');
        el.textContent = err.message;
        el.classList.remove('hidden');
      }
    });
  }

  // ------------------------------------------------- firm data, platform (M11)

  function openDeleteFirm() {
    const name = ws.org ? ws.org.name : '';
    openDrawer('Delete firm', 'PERMANENT', `
      <div class="alert alert-error">This deletes ${h(name)} and everything in it at once: members, clients, tasks, rates, audit trail and research history. It cannot be undone. Download your data first.</div>
      <form id="del-form" class="ws-form">
        <div class="form-group"><label for="del-name">Type the firm's name: ${h(name)}</label>
          <input type="text" id="del-name" class="text-input" required autocomplete="off"></div>
        <div class="form-group"><label for="del-password">Your password</label>
          <input type="password" id="del-password" class="text-input" required autocomplete="current-password"></div>
        ${ws.me.user.totp_enabled ? `<div class="form-group"><label for="del-code">Two-factor code</label>
          <input type="text" id="del-code" class="text-input" required autocomplete="one-time-code"></div>` : ''}
        <div id="del-error" class="alert alert-error hidden"></div>
        <button type="submit" class="btn btn-danger">Delete the firm for good</button>
      </form>`);
    document.getElementById('del-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const code = document.getElementById('del-code');
      try {
        await api('/org/delete', { method: 'POST', json: {
          confirm_name: document.getElementById('del-name').value,
          password: document.getElementById('del-password').value,
          code: code ? code.value.trim() : null,
        } });
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(CLIENT_KEY);
        window.location.reload();
      } catch (err) {
        const el = document.getElementById('del-error');
        el.textContent = err.message;
        el.classList.remove('hidden');
      }
    });
  }

  const ROLE_NAMES = { staff: 'Staff', manager: 'Manager', admin: 'Admin', owner: 'Owner' };

  function platformView(view) {
    ws.pview = view;
    ['firms', 'users', 'audit'].forEach((v) => {
      document.getElementById(`pv-${v}`).classList.toggle('hidden', v !== view);
      document.getElementById(`pview-${v}`).classList.toggle('active', v === view);
    });
    const run = { firms: renderPlatform, users: renderPlatformUsers, audit: renderPlatformAudit }[view];
    run().catch((err) => toast(err.message, 'error'));
  }

  async function renderPlatformUsers() {
    const q = document.getElementById('pu-search').value.trim();
    const params = new URLSearchParams({ status: document.getElementById('pu-status').value });
    if (q) params.set('q', q);
    if (ws.puFirm) params.set('firm_id', ws.puFirm.id);
    const badge = document.getElementById('pu-firm');
    badge.classList.toggle('hidden', !ws.puFirm);
    if (ws.puFirm) badge.innerHTML = `${h(ws.puFirm.name)} <button type="button" class="text-link" id="pu-firm-clear" aria-label="Show all firms">x</button>`;
    const clear = document.getElementById('pu-firm-clear');
    if (clear) clear.addEventListener('click', () => { ws.puFirm = null; renderPlatformUsers().catch(() => {}); });
    const seq = (ws.puSeq = (ws.puSeq || 0) + 1);
    const users = await api(`/platform/users?${params}`);
    if (seq !== ws.puSeq) return; // a newer search has started; drop this older answer
    ws.puUsers = users;
    const status = (u) => {
      if (!u.is_active) return '<span class="badge badge-gray">Deactivated</span>';
      if (!u.firm_active) return '<span class="badge badge-gray">Firm deactivated</span>';
      if (u.locked) return '<span class="badge badge-red">Locked out</span>';
      if (!u.last_login_at) return '<span class="badge badge-amber">Never signed in</span>';
      return '<span class="badge badge-green">Active</span>';
    };
    const table = document.getElementById('pu-table');
    table.innerHTML = users.length ? `
      <thead><tr><th>Name</th><th>Firm</th><th>Role</th><th>Sign-in</th><th>Last sign-in</th><th>Status</th><th></th></tr></thead>
      <tbody>${users.map((u) => `
        <tr class="${u.is_active ? '' : 'ws-muted'}">
          <td><strong>${h(u.full_name)}</strong><div class="ws-task-sub">${h(u.email)}</div></td>
          <td><button type="button" class="text-link" data-pu-firm="${u.firm_id}" data-pu-firm-name="${h(u.firm_name)}">${h(u.firm_name)}</button></td>
          <td>${h(ROLE_NAMES[u.role] || u.role)}</td>
          <td>${['Password', u.totp_enabled ? '2FA' : null, ...u.sign_in_with.map((p) => (p === 'google' ? 'Google' : 'Microsoft'))].filter(Boolean).map(h).join(', ')}</td>
          <td>${u.last_login_at ? fmtWhen(u.last_login_at) : '-'}</td>
          <td>${status(u)}</td>
          <td><button type="button" class="btn btn-outline btn-sm" data-pu-manage="${u.id}">Manage</button></td>
        </tr>`).join('')}</tbody>`
      : '<tbody><tr><td class="ws-empty">No users match.</td></tr></tbody>';
    table.querySelectorAll('[data-pu-firm]').forEach((b) => b.addEventListener('click', () => {
      ws.puFirm = { id: Number(b.dataset.puFirm), name: b.dataset.puFirmName };
      renderPlatformUsers().catch((err) => toast(err.message, 'error'));
    }));
    table.querySelectorAll('[data-pu-manage]').forEach((b) => b.addEventListener('click', () => {
      openPlatformUser(users.find((u) => u.id === Number(b.dataset.puManage)));
    }));
  }

  function openPlatformUser(u) {
    if (!u) return;
    const self = ws.me && ws.me.user.id === u.id;
    openDrawer(u.full_name, 'PLATFORM USER', `
      <dl class="ws-dl">
        <dt>Email</dt><dd>${h(u.email)}</dd>
        <dt>Firm</dt><dd>${h(u.firm_name)}${u.firm_active ? '' : ' (deactivated)'}</dd>
        <dt>Joined</dt><dd>${u.created_at ? h(fmtDate(u.created_at.slice(0, 10))) : '-'}</dd>
        <dt>Last sign-in</dt><dd>${u.last_login_at ? fmtWhen(u.last_login_at) : 'Never'}</dd>
        <dt>Two-factor</dt><dd>${u.totp_enabled ? 'On' : 'Off'}</dd>
        <dt>Google / Microsoft</dt><dd>${u.sign_in_with.length ? u.sign_in_with.map(h).join(', ') : 'Not linked'}</dd>
      </dl>
      ${self ? '<div class="alert alert-info">This is you. Change your own account from the account menu.</div>' : `
      <form id="pu-role-form" class="ws-form">
        <div class="form-group"><label for="pu-role">Role in ${h(u.firm_name)}</label>
          <select id="pu-role" class="select-input">${Object.entries(ROLE_NAMES).map(([k, v]) => `<option value="${k}" ${k === u.role ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
      </form>
      <div class="pu-actions">
        <button type="button" class="btn btn-outline" data-pu-do="reset-password">Reset password (one-time password)</button>
        ${u.locked ? '<button type="button" class="btn btn-outline" data-pu-do="unlock">Unlock sign-in</button>' : ''}
        <button type="button" class="btn btn-outline" data-pu-do="sign-out">Sign out of every device</button>
        ${u.totp_enabled ? '<button type="button" class="btn btn-outline" data-pu-do="reset-2fa">Turn off two-factor (lost phone)</button>' : ''}
        ${u.sign_in_with.length ? '<button type="button" class="btn btn-outline" data-pu-do="unlink-sign-in">Remove Google / Microsoft sign-in</button>' : ''}
        <button type="button" class="btn ${u.is_active ? 'btn-danger' : 'btn-primary'}" data-pu-do="${u.is_active ? 'deactivate' : 'reactivate'}">${u.is_active ? 'Deactivate user' : 'Reactivate user'}</button>
      </div>
      <div id="pu-result" class="hidden"></div>`}`);
    if (self) return;
    const done = async (fresh, message) => {
      toast(message);
      await renderPlatformUsers().catch(() => {});
      openPlatformUser(ws.puUsers.find((x) => x.id === u.id) || fresh);
    };
    document.getElementById('pu-role').addEventListener('change', async (e) => {
      try {
        const fresh = await api(`/platform/users/${u.id}`, { method: 'PATCH', json: { role: e.target.value } });
        await done(fresh, `Role changed to ${ROLE_NAMES[e.target.value]}.`);
      } catch (err) { toast(err.message, 'error'); e.target.value = u.role; }
    });
    const CONFIRM = {
      'reset-password': `Give ${u.full_name} a one-time password? Their current password stops working and they are signed out.`,
      'reset-2fa': `Turn off two-factor sign-in for ${u.full_name}? Only do this after confirming who they are.`,
      deactivate: `Deactivate ${u.full_name}? They are signed out and cannot sign in.`,
      'unlink-sign-in': `Remove ${u.full_name}'s Google / Microsoft sign-in?`,
    };
    document.querySelectorAll('[data-pu-do]').forEach((b) => b.addEventListener('click', async () => {
      const act = b.dataset.puDo;
      if (CONFIRM[act] && !confirm(CONFIRM[act])) return;
      b.disabled = true;
      try {
        if (act === 'reset-password') {
          const r = await api(`/platform/users/${u.id}/reset-password`, { method: 'POST' });
          await renderPlatformUsers().catch(() => {});
          const box = document.getElementById('pu-result');
          box.className = 'alert alert-success';
          box.innerHTML = `One-time password for ${h(u.email)}: <div class="pu-temp">${h(r.temporary_password)}</div>Pass it on privately. They choose a new password when they sign in. It is not shown again.`;
          b.disabled = false;
          return;
        }
        const fresh = act === 'deactivate' || act === 'reactivate'
          ? await api(`/platform/users/${u.id}`, { method: 'PATCH', json: { is_active: act === 'reactivate' } })
          : await api(`/platform/users/${u.id}/${act}`, { method: 'POST' });
        await done(fresh, {
          deactivate: 'User deactivated.', reactivate: 'User reactivated.', unlock: 'Sign-in unlocked.',
          'sign-out': 'Signed out everywhere.', 'reset-2fa': 'Two-factor turned off.',
          'unlink-sign-in': 'Google / Microsoft sign-in removed.',
        }[act]);
      } catch (err) { toast(err.message, 'error'); b.disabled = false; }
    }));
  }

  async function renderPlatformAudit() {
    const events = await api('/platform/audit');
    document.getElementById('pa-feed').innerHTML = events.length
      ? events.map((e) => `<div class="ws-feed-item pa-item"><div>${h(e.summary)}</div><div class="ws-task-sub">${h(e.firm_name)} · ${fmtWhen(e.at)}</div></div>`).join('')
      : '<p class="ws-empty">No platform changes yet.</p>';
  }

  async function renderPlatform() {
    if (ws.pview && ws.pview !== 'firms') { platformView(ws.pview); return; }
    const q = document.getElementById('platform-search').value.trim();
    const [stats, firms] = await Promise.all([
      api('/platform/stats'),
      api(`/platform/firms${q ? `?q=${encodeURIComponent(q)}` : ''}`),
    ]);
    document.getElementById('platform-stats').innerHTML = [
      ['Firms', `${stats.active_firms} active of ${stats.firms}`],
      ['New firms, 30 days', stats.new_firms_30d],
      ['Users', stats.members],
      ['Signed in, 30 days', stats.signed_in_30d],
      ['With 2FA', stats.members_with_2fa],
      ['Clients', stats.clients],
    ].map(([k, v]) => `<div class="ws-stat"><span class="ws-stat-label">${h(k)}</span><span class="ws-stat-value">${h(v)}</span></div>`).join('');
    const table = document.getElementById('platform-table');
    table.innerHTML = `
      <thead><tr><th>Firm</th><th>Plan</th><th>Seats</th><th>Members</th><th>Clients</th><th>Open tasks</th><th>Last activity</th><th>Status</th></tr></thead>
      <tbody>${firms.map((f) => `
        <tr class="${f.is_active ? '' : 'ws-muted'}">
          <td><strong>${h(f.name)}</strong><div class="ws-task-sub">${h(f.slug)}</div></td>
          <td><input type="text" class="text-input ws-inline-select" value="${h(f.plan)}" data-plan="${f.id}" maxlength="30" aria-label="Plan"></td>
          <td><input type="number" class="text-input ws-inline-select ws-seat-input" value="${f.seat_limit}" min="0" data-seats="${f.id}" aria-label="Seat limit (0 = unlimited)"></td>
          <td><button type="button" class="text-link" data-firm-users="${f.id}" data-firm-name="${h(f.name)}" title="Show this firm's users">${f.members}</button></td><td>${f.clients}</td><td>${f.open_tasks}</td>
          <td>${f.last_activity_at ? fmtWhen(f.last_activity_at) : '-'}</td>
          <td><button type="button" class="text-link" data-firm-active="${f.id}" data-active="${f.is_active}">${f.is_active ? 'Active: deactivate' : 'Deactivated: activate'}</button></td>
        </tr>`).join('')}</tbody>`;
    const save = async (id, body, message) => {
      try { await api(`/platform/firms/${id}`, { method: 'PATCH', json: body }); toast(message); } catch (err) { toast(err.message, 'error'); }
      renderPlatform().catch(() => {});
    };
    table.querySelectorAll('[data-firm-users]').forEach((b) => b.addEventListener('click', () => {
      ws.puFirm = { id: Number(b.dataset.firmUsers), name: b.dataset.firmName };
      platformView('users');
    }));
    table.querySelectorAll('[data-plan]').forEach((el) => el.addEventListener('change', () => save(el.dataset.plan, { plan: el.value.trim() }, 'Plan saved.')));
    table.querySelectorAll('[data-seats]').forEach((el) => el.addEventListener('change', () => save(el.dataset.seats, { seat_limit: Number(el.value) }, 'Seat limit saved.')));
    table.querySelectorAll('[data-firm-active]').forEach((b) => b.addEventListener('click', () => {
      const active = b.dataset.active === 'true';
      if (active && !confirm('Deactivate this firm? All its members are signed out and cannot sign in.')) return;
      save(b.dataset.firmActive, { is_active: !active }, active ? 'Firm deactivated.' : 'Firm activated.');
    }));
  }

  // ------------------------------------------------------- two-factor (M10)

  function openTwoFactorDrawer(forced) {
    const on = ws.me.user.totp_enabled;
    openDrawer('Two-factor sign-in', forced ? 'REQUIRED' : 'ACCOUNT', on ? `
      <div class="alert alert-success">Two-factor sign-in is on. Each sign-in asks for a code from your authenticator app.</div>
      <form id="tf-codes-form" class="ws-form">
        <div class="form-group"><label for="tf-codes-code">Code from your app, to get new recovery codes</label>
          <input type="text" id="tf-codes-code" class="text-input" inputmode="numeric" autocomplete="one-time-code" required></div>
        <button type="submit" class="btn btn-secondary">New recovery codes</button>
      </form>
      <form id="tf-off-form" class="ws-form">
        <div class="form-group"><label for="tf-off-password">Password</label>
          <input type="password" id="tf-off-password" class="text-input" autocomplete="current-password" required></div>
        <div class="form-group"><label for="tf-off-code">Code from your app (or a recovery code)</label>
          <input type="text" id="tf-off-code" class="text-input" autocomplete="one-time-code" required></div>
        <button type="submit" class="btn btn-outline">Turn off</button>
      </form>
      <div id="tf-error" class="alert alert-error hidden"></div>
      <div id="tf-result"></div>` : `
      ${forced ? '<div class="alert alert-warning">Your firm requires two-factor sign-in. Turn it on to continue.</div>' : ''}
      <p class="section-desc">Use any authenticator app (Google Authenticator, Microsoft Authenticator, 1Password and others). Each sign-in will ask for the 6-digit code it shows.</p>
      <form id="tf-setup-form" class="ws-form">
        <div class="form-group"><label for="tf-password">Confirm your password</label>
          <input type="password" id="tf-password" class="text-input" autocomplete="current-password" required></div>
        <button type="submit" class="btn btn-primary">Start</button>
      </form>
      <div id="tf-step2" class="hidden">
        <p class="section-desc">In the app, add an account and enter this key (time-based):</p>
        <p class="tf-secret" id="tf-secret"></p>
        <p class="section-desc"><a id="tf-uri" class="text-link" href="#">Open in an authenticator app on this device</a></p>
        <form id="tf-enable-form" class="ws-form">
          <div class="form-group"><label for="tf-code">The 6-digit code the app shows</label>
            <input type="text" id="tf-code" class="text-input" inputmode="numeric" autocomplete="one-time-code" required minlength="6" maxlength="6"></div>
          <button type="submit" class="btn btn-primary">Turn on</button>
        </form>
      </div>
      <div id="tf-error" class="alert alert-error hidden"></div>
      <div id="tf-result"></div>`);
    const fail = (err) => {
      const el = document.getElementById('tf-error');
      el.textContent = err.message;
      el.classList.remove('hidden');
    };
    const showCodes = (codes) => {
      document.getElementById('tf-result').innerHTML = `
        <div class="alert alert-warning">Save these recovery codes somewhere safe. Each works once if you lose your phone. They are shown only now.</div>
        <pre class="tf-codes">${codes.map(h).join('\n')}</pre>
        <button type="button" class="btn btn-primary" id="tf-done">Done</button>`;
      document.getElementById('tf-done').addEventListener('click', async () => { closeDrawer(); await start(); });
    };
    const q = (id) => document.getElementById(id);
    if (on) {
      q('tf-codes-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        try { showCodes((await api('/auth/2fa/recovery-codes', { method: 'POST', json: { code: q('tf-codes-code').value.trim() } })).recovery_codes); } catch (err) { fail(err); }
      });
      q('tf-off-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        try {
          await api('/auth/2fa/disable', { method: 'POST', json: { password: q('tf-off-password').value, code: q('tf-off-code').value.trim() } });
          ws.me.user.totp_enabled = false;
          closeDrawer();
          toast('Two-factor sign-in is off.');
        } catch (err) { fail(err); }
      });
      return;
    }
    q('tf-setup-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const r = await api('/auth/2fa/setup', { method: 'POST', json: { password: q('tf-password').value } });
        q('tf-secret').textContent = r.secret.replace(/(.{4})/g, '$1 ').trim();
        q('tf-uri').href = r.otpauth_uri;
        q('tf-setup-form').classList.add('hidden');
        q('tf-step2').classList.remove('hidden');
        q('tf-code').focus();
      } catch (err) { fail(err); }
    });
    q('tf-enable-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const r = await api('/auth/2fa/enable', { method: 'POST', json: { code: q('tf-code').value.trim() } });
        ws.me.user.totp_enabled = true;
        q('tf-step2').classList.add('hidden');
        showCodes(r.recovery_codes);
      } catch (err) { fail(err); }
    });
  }

  // ------------------------------------------------------------- workspace

  async function start() {
    try {
      ws.me = await api('/auth/me');
    } catch (err) {
      localStorage.removeItem(TOKEN_KEY);
      showAuth(err.status === 401 ? null : err.message);
      return;
    }
    hideAuth();
    const { user, org } = ws.me;
    document.getElementById('user-menu').classList.remove('hidden');
    document.getElementById('client-context').classList.remove('hidden');
    document.getElementById('user-avatar').textContent = initials(user.full_name);
    document.getElementById('user-name').textContent = user.full_name;
    document.getElementById('user-firm').textContent = org.name;
    document.getElementById('user-dropdown-meta').innerHTML =
      `<strong>${h(user.email)}</strong><span>${h(ROLE_LABEL[user.role])} at ${h(org.name)}</span>`;
    renderReminderToggle();
    const signInBtn = document.getElementById('header-signin');
    if (signInBtn) signInBtn.remove();

    document.querySelectorAll('.ws-only').forEach((el) => el.classList.remove('hidden'));
    document.querySelectorAll('.mgr-only').forEach((el) => el.classList.toggle('hidden', !can('manage_clients')));
    document.querySelectorAll('.admin-only').forEach((el) => el.classList.toggle('hidden', !can('manage_team')));
    document.getElementById('nav-platform').classList.toggle('hidden', !ws.me.platform_admin);

    if (ws.me.must_enroll_2fa) {
      // The firm requires two-factor sign-in: nothing else answers until it is on.
      if (user.must_change_password) openPasswordDrawer(true);
      else openTwoFactorDrawer(true);
      return;
    }
    await Promise.all([loadUsers(), loadClientOptions()]);
    goto('tab-dashboard');
    document.body.dataset.wsReady = '1'; // the workspace has loaded: browser tests wait for this
    if (user.must_change_password) openPasswordDrawer(true);
  }

  function goto(tabId) {
    const tab = document.querySelector(`.nav-tab[data-tab="${tabId}"]`);
    if (tab) tab.click();
  }

  async function loadUsers() {
    try { ws.users = await api('/org/users'); } catch (_) { ws.users = []; }
  }

  async function loadClientOptions() {
    try { ws.clients = await api('/clients'); } catch (_) { ws.clients = []; }
    const sel = document.getElementById('client-context-select');
    const saved = localStorage.getItem(CLIENT_KEY);
    sel.innerHTML = '<option value="">No client selected</option>' +
      ws.clients.map((c) => `<option value="${c.id}">${h(c.name)} (${h(c.gstin)})</option>`).join('');
    if (saved && ws.clients.some((c) => String(c.id) === saved)) sel.value = saved;
    else localStorage.removeItem(CLIENT_KEY);
  }

  function userOptions(selected, { includeNone = true } = {}) {
    const active = ws.users.filter((u) => u.is_active);
    return (includeNone ? `<option value="">Unassigned</option>` : '') +
      active.map((u) => `<option value="${u.id}" ${u.id === selected ? 'selected' : ''}>${h(u.full_name)}</option>`).join('');
  }

  function bindTabs() {
    document.querySelectorAll('.nav-tab').forEach((tab) => tab.addEventListener('click', () => {
      if (!ws.me) return;
      const loaders = {
        'tab-dashboard': renderDashboard,
        'tab-tasks': renderTasks,
        'tab-clients': renderClients,
        'tab-team': renderTeam,
        'tab-activity': renderActivity,
        'tab-platform': renderPlatform,
        'tab-notices': () => (window.gstcNotices ? window.gstcNotices.render() : Promise.resolve()),
        'tab-returns': () => (window.gstcFilings ? window.gstcFilings.render() : Promise.resolve()),
        'tab-invoice': renderRates,
      };
      const fn = loaders[tab.dataset.tab];
      if (fn) fn().catch((err) => toast(err.message, 'error'));
    }));
    document.querySelectorAll('[data-goto]').forEach((b) => b.addEventListener('click', () => goto(b.dataset.goto)));
  }

  // -------------------------------------------------------------- dashboard

  function taskRowsCompact(tasks) {
    if (!tasks.length) return '<p class="ws-empty">No open tasks.</p>';
    return `<ul class="ws-task-list">${tasks.map((t) => `
      <li class="ws-task-item" data-task="${t.id}">
        <div><span class="ws-task-title">${h(t.title)}</span>
        <span class="ws-task-sub">${h(t.client_name || '')}</span></div>
        <div class="ws-task-meta">
          <span class="badge ${STATUS_BADGE[t.status]}">${STATUS_LABEL[t.status]}</span>
          <span class="${t.overdue ? 'ws-overdue' : 'ws-due'}">${t.overdue ? 'Overdue ' : 'Due '}${fmtDate(t.due_date)}</span>
        </div>
      </li>`).join('')}</ul>`;
  }

  function feed(items) {
    if (!items.length) return '<p class="ws-empty">No activity yet.</p>';
    return items.map((a) => `
      <div class="ws-feed-item">
        <span class="avatar avatar-sm">${h(initials(a.user_name || 'System'))}</span>
        <div><div class="ws-feed-text">${h(a.summary)}</div>
        <div class="ws-feed-when">${fmtWhen(a.created_at)}${a.client_id ? ` &middot; ${h((ws.clients.find((c) => c.id === a.client_id) || {}).name || 'client')}` : ''}</div></div>
      </div>`).join('');
  }

  async function renderDashboard() {
    const d = await api('/dashboard');
    const seats = d.seat_limit ? `${d.seats_used} / ${d.seat_limit}` : `${d.seats_used}`;
    const open = d.tasks_by_status.todo + d.tasks_by_status.in_progress + d.tasks_by_status.review;
    const cards = [
      ['Open tasks', open, `${d.tasks_by_status.review} waiting for review`, ''],
      ['Overdue', d.overdue, 'past their due date', d.overdue ? 'ws-stat-danger' : ''],
      ['Due in 7 days', d.due_next_7_days, 'plan the week', d.due_next_7_days ? 'ws-stat-warn' : ''],
      ['Open notices', d.open_notices, d.notices_overdue ? `${d.notices_overdue} past the reply date` : 'replies on track',
        d.notices_overdue ? 'ws-stat-danger' : ''],
      ['Clients', d.clients, 'active in portfolio', ''],
      ['Team seats', seats, d.seat_limit ? 'used of plan' : 'unlimited plan', ''],
    ];
    document.getElementById('dash-cards').innerHTML = cards.map(([label, value, sub, cls]) => `
      <div class="ws-stat ${cls}"><span class="ws-stat-label">${label}</span>
      <span class="ws-stat-value">${h(value)}</span><span class="ws-stat-sub">${sub}</span></div>`).join('');
    document.getElementById('dash-my-tasks').innerHTML = taskRowsCompact(d.my_open_tasks);
    document.getElementById('dash-activity').innerHTML = feed(d.recent_activity);
    bindTaskLinks(document.getElementById('dash-my-tasks'));
    const teamCard = document.getElementById('dash-team-card');
    teamCard.classList.toggle('hidden', !d.team.length);
    if (d.team.length) {
      document.getElementById('dash-team').innerHTML = `
        <thead><tr><th>Member</th><th>Role</th><th>Clients</th><th>Open</th><th>Overdue</th><th>Done (30 days)</th></tr></thead>
        <tbody>${d.team.map((w) => `<tr>
          <td><span class="ws-person"><span class="avatar avatar-sm">${h(initials(w.full_name))}</span>${h(w.full_name)}</span></td>
          <td>${ROLE_LABEL[w.role]}</td><td>${w.clients}</td><td>${w.open_tasks}</td>
          <td>${w.overdue_tasks ? `<span class="badge badge-red">${w.overdue_tasks}</span>` : '0'}</td>
          <td>${w.done_last_30_days}</td></tr>`).join('')}</tbody>`;
    }
  }

  // ------------------------------------------------------------------ tasks

  function bindTaskLinks(root) {
    root.querySelectorAll('[data-task]').forEach((el) => el.addEventListener('click', (e) => {
      if (e.target.closest('select, button, input')) return;
      openTask(Number(el.dataset.task));
    }));
  }

  async function renderTasks() {
    const params = new URLSearchParams();
    const assignee = document.getElementById('task-filter-assignee').value;
    const status = document.getElementById('task-filter-status').value;
    if (assignee) params.set('assignee', assignee);
    if (status) params.set('status', status);
    if (document.getElementById('task-filter-overdue').checked) params.set('overdue', 'true');
    const tasks = await api(`/tasks?${params}`);
    const mgr = can('assign_tasks');
    const table = document.getElementById('tasks-table');
    table.innerHTML = `
      <thead><tr><th>Task</th><th>Client</th><th>Type</th><th>Due</th><th>Status</th><th>Assignee</th></tr></thead>
      <tbody>${tasks.length ? tasks.map((t) => `
        <tr data-task="${t.id}" class="ws-clickable ${t.overdue ? 'ws-row-overdue' : ''}">
          <td><span class="font-bold">${h(t.title)}</span>${t.priority === 'high' ? ' <span class="badge badge-red">High</span>' : ''}</td>
          <td>${h(t.client_name)}</td>
          <td><span class="badge badge-gray">${KIND_LABEL[t.kind] || h(t.kind)}</span></td>
          <td class="${t.overdue ? 'ws-overdue' : ''}">${fmtDate(t.due_date)}</td>
          <td><select class="select-input ws-inline-select" data-status="${t.id}">
            ${Object.entries(STATUS_LABEL).map(([k, v]) => `<option value="${k}" ${k === t.status ? 'selected' : ''}>${v}</option>`).join('')}
          </select></td>
          <td>${mgr || t.assignee_id === null
            ? `<select class="select-input ws-inline-select" data-assignee="${t.id}">${mgr ? userOptions(t.assignee_id) : `<option value="">Unassigned</option><option value="${ws.me.user.id}">Assign to me</option>`}</select>`
            : h(userName(t.assignee_id) || '-')}</td>
        </tr>`).join('') : '<tr><td colspan="6" class="ws-empty">No tasks match. Managers can create tasks with "Generate compliance calendar".</td></tr>'}
      </tbody>`;
    table.querySelectorAll('[data-status]').forEach((sel) => sel.addEventListener('change', () =>
      updateTask(Number(sel.dataset.status), { status: sel.value })));
    table.querySelectorAll('[data-assignee]').forEach((sel) => sel.addEventListener('change', () =>
      updateTask(Number(sel.dataset.assignee), { assignee_id: sel.value ? Number(sel.value) : null })));
    bindTaskLinks(table);
  }

  async function updateTask(id, patch, rerender = renderTasks) {
    try {
      await api(`/tasks/${id}`, { method: 'PATCH', json: patch });
      toast('Task updated.');
    } catch (err) {
      toast(err.message, 'error');
    }
    await rerender();
  }

  async function openTask(id) {
    const t = await api(`/tasks/${id}`);
    const comments = await api(`/tasks/${id}/comments`);
    openDrawer(t.title, KIND_LABEL[t.kind] || 'TASK', `
      <dl class="ws-dl">
        <dt>Client</dt><dd>${h(t.client_name)}</dd>
        <dt>Period</dt><dd>${h(t.period || '-')}</dd>
        <dt>Due</dt><dd class="${t.overdue ? 'ws-overdue' : ''}">${fmtDate(t.due_date)}</dd>
        <dt>Status</dt><dd><span class="badge ${STATUS_BADGE[t.status]}">${STATUS_LABEL[t.status]}</span></dd>
        <dt>Assignee</dt><dd>${h(userName(t.assignee_id) || 'Unassigned')}</dd>
        ${t.completed_at ? `<dt>Completed</dt><dd>${fmtWhen(t.completed_at)}</dd>` : ''}
      </dl>
      <form id="task-notes-form" class="ws-form">
        <div class="form-group"><label for="task-notes">Working notes</label>
        <textarea id="task-notes" class="ask-textarea" rows="4" maxlength="5000">${h(t.notes || '')}</textarea></div>
        <button type="submit" class="btn btn-secondary">Save notes</button>
      </form>
      <h4 class="panel-subtitle ws-mt">Discussion</h4>
      <div class="ws-comments">${comments.length ? comments.map((c) => `
        <div class="ws-comment"><span class="avatar avatar-sm">${h(initials(c.user_name))}</span>
        <div><div class="ws-comment-head"><strong>${h(c.user_name || 'Former member')}</strong> <span>${fmtWhen(c.created_at)}</span></div>
        <div class="ws-comment-body">${h(c.body)}</div></div></div>`).join('') : '<p class="ws-empty">No comments yet.</p>'}</div>
      <form id="task-comment-form" class="ws-form">
        <textarea id="task-comment" class="ask-textarea" rows="2" maxlength="5000" placeholder="Add a review note..." required></textarea>
        <button type="submit" class="btn btn-primary">Comment</button>
      </form>
      ${can('assign_tasks') ? '<button type="button" class="btn btn-outline ws-danger ws-mt" id="task-delete">Delete task</button>' : ''}`);
    document.getElementById('task-notes-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      await updateTask(id, { notes: document.getElementById('task-notes').value }, async () => {});
    });
    document.getElementById('task-comment-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await api(`/tasks/${id}/comments`, { method: 'POST', json: { body: document.getElementById('task-comment').value } });
        openTask(id);
      } catch (err) { toast(err.message, 'error'); }
    });
    const del = document.getElementById('task-delete');
    if (del) del.addEventListener('click', async () => {
      if (!confirm('Delete this task for good?')) return;
      try { await api(`/tasks/${id}`, { method: 'DELETE' }); closeDrawer(); toast('Task deleted.'); renderTasks(); } catch (err) { toast(err.message, 'error'); }
    });
  }

  function openNewTask(clientId) {
    const mgr = can('assign_tasks');
    openDrawer('New task', 'TASK', `
      <form id="new-task-form" class="ws-form">
        <div class="form-group"><label for="nt-client">Client</label>
          <select id="nt-client" class="select-input" required>${ws.clients.map((c) => `<option value="${c.id}" ${c.id === clientId ? 'selected' : ''}>${h(c.name)}</option>`).join('')}</select></div>
        <div class="form-group"><label for="nt-title">Title</label><input id="nt-title" class="text-input" required minlength="2" maxlength="300"></div>
        <div class="form-grid">
          <div class="form-group"><label for="nt-kind">Type</label><select id="nt-kind" class="select-input">
            ${Object.entries(KIND_LABEL).map(([k, v]) => `<option value="${k}" ${k === 'other' ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
          <div class="form-group"><label for="nt-period">Period (e.g. 2026-11)</label><input id="nt-period" class="text-input" maxlength="20"></div>
          <div class="form-group"><label for="nt-due">Due date</label><input type="date" id="nt-due" class="date-input"></div>
          <div class="form-group"><label for="nt-priority">Priority</label><select id="nt-priority" class="select-input">
            <option value="normal">Normal</option><option value="high">High</option><option value="low">Low</option></select></div>
        </div>
        ${mgr ? `<div class="form-group"><label for="nt-assignee">Assignee</label><select id="nt-assignee" class="select-input">${userOptions(null)}</select></div>` : '<p class="section-desc">The task will be assigned to you.</p>'}
        <div class="form-group"><label for="nt-notes">Notes</label><textarea id="nt-notes" class="ask-textarea" rows="3" maxlength="5000"></textarea></div>
        <button type="submit" class="btn btn-primary">Create task</button>
      </form>`);
    document.getElementById('new-task-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const assigneeEl = document.getElementById('nt-assignee');
      try {
        await api('/tasks', {
          method: 'POST',
          json: {
            client_id: Number(document.getElementById('nt-client').value),
            title: document.getElementById('nt-title').value,
            kind: document.getElementById('nt-kind').value,
            period: document.getElementById('nt-period').value || null,
            due_date: document.getElementById('nt-due').value || null,
            priority: document.getElementById('nt-priority').value,
            assignee_id: assigneeEl && assigneeEl.value ? Number(assigneeEl.value) : null,
            notes: document.getElementById('nt-notes').value || null,
          },
        });
        closeDrawer();
        toast('Task created.');
        renderTasks();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  function openGenerate() {
    const now = new Date();
    const prev = new Date(now.getFullYear(), now.getMonth() - 1, 1);
    openDrawer('Generate compliance calendar', 'CALENDAR', `
      <p class="section-desc">Creates GSTR-1, GSTR-3B and ITC reconciliation tasks for every active client for the chosen tax period,
      using standard statutory due dates (quarterly filers get QRMP tasks at quarter end). Each task goes to the client's assigned employee.
      Tasks that already exist are skipped, so it is safe to run again.</p>
      <form id="gen-form" class="ws-form">
        <div class="form-grid">
          <div class="form-group"><label for="gen-month">Tax period</label>
            <input type="month" id="gen-month" class="date-input" required value="${prev.getFullYear()}-${String(prev.getMonth() + 1).padStart(2, '0')}"></div>
          <div class="form-group"><label class="ws-check"><input type="checkbox" id="gen-annual"> Also add GSTR-9 for the previous financial year</label></div>
        </div>
        <div class="alert alert-warning">Due dates are often extended by notification. Confirm before relying on a date.</div>
        <button type="submit" class="btn btn-primary">Generate tasks</button>
      </form>`);
    document.getElementById('gen-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const [year, month] = document.getElementById('gen-month').value.split('-').map(Number);
      try {
        const r = await api('/tasks/generate', { method: 'POST', json: { year, month, include_annual: document.getElementById('gen-annual').checked } });
        closeDrawer();
        toast(`${r.created} tasks created, ${r.skipped_existing} already existed.`);
        renderTasks();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  // ---------------------------------------------------------------- clients

  async function renderClients() {
    const params = new URLSearchParams();
    const q = document.getElementById('client-search').value.trim();
    const assigned = document.getElementById('client-filter-assigned').value;
    if (q) params.set('q', q);
    if (assigned) params.set('assigned', assigned);
    const clients = await api(`/clients?${params}`);
    const table = document.getElementById('clients-table');
    table.innerHTML = `
      <thead><tr><th>Client</th><th>GSTIN / TRN</th><th>Filing</th><th>Assigned to</th><th>Open tasks</th><th>Overdue</th></tr></thead>
      <tbody>${clients.length ? clients.map((c) => `
        <tr data-client="${c.id}" class="ws-clickable">
          <td><span class="font-bold">${h(c.name)}</span>${c.trade_name ? `<div class="ws-task-sub">${h(c.trade_name)}</div>` : ''}</td>
          <td><code>${h(c.gstin)}</code>${c.country === 'AE' ? ' <span class="badge badge-gray">UAE VAT</span>' : ''}</td>
          <td>${c.filing_frequency === 'quarterly' ? (c.country === 'AE' ? 'Quarterly' : 'Quarterly (QRMP)') : 'Monthly'}</td>
          <td>${h(userName(c.assigned_to) || '-')}</td>
          <td>${c.open_tasks}</td>
          <td>${c.overdue_tasks ? `<span class="badge badge-red">${c.overdue_tasks}</span>` : '0'}</td>
        </tr>`).join('') : `<tr><td colspan="6" class="ws-empty">No clients yet.${can('manage_clients') ? ' Add one, or import a CSV.' : ''}</td></tr>`}
      </tbody>`;
    table.querySelectorAll('[data-client]').forEach((row) => row.addEventListener('click', () => openClient(Number(row.dataset.client))));
  }

  function clientForm(c) {
    const mgr = can('manage_clients');
    const dis = mgr ? '' : 'disabled';
    return `
      <form id="client-form" class="ws-form">
        <div class="form-grid">
          <div class="form-group"><label for="cf-name">Legal name</label><input id="cf-name" class="text-input" required minlength="2" maxlength="200" value="${h(c ? c.name : '')}" ${dis}></div>
          <div class="form-group"><label for="cf-trade">Trade name</label><input id="cf-trade" class="text-input" maxlength="200" value="${h(c ? c.trade_name : '')}" ${dis}></div>
          <div class="form-group"><label for="cf-country">Country of registration</label><select id="cf-country" class="select-input" ${c ? 'disabled' : ''}>
            <option value="IN" ${c && c.country === 'AE' ? '' : 'selected'}>India (GST)</option>
            <option value="AE" ${c && c.country === 'AE' ? 'selected' : ''}>United Arab Emirates (VAT)</option></select></div>
          <div class="form-group"><label for="cf-gstin" id="cf-gstin-label">${c && c.country === 'AE' ? 'TRN' : 'GSTIN'}</label><input id="cf-gstin" class="text-input" required maxlength="20" value="${h(c ? c.gstin : '')}" ${c ? 'disabled' : ''} placeholder="${c && c.country === 'AE' ? '100123456700003' : '29ABCCE1234F1ZY'}"></div>
          <div class="form-group" id="cf-tan-group" ${c && c.country === 'AE' ? 'hidden' : ''}><label for="cf-tan">TAN (if the client deducts TDS)</label><input id="cf-tan" class="text-input" maxlength="12" placeholder="BLRA12345B" value="${h(c ? c.tan || '' : '')}" ${dis}></div>
          ${c && c.pan ? `<div class="form-group"><label>PAN (from the GSTIN)</label><input class="text-input" value="${h(c.pan)}" disabled></div>` : ''}
          <div class="form-group"><label for="cf-freq">Filing frequency</label><select id="cf-freq" class="select-input" ${dis}>
            <option value="monthly" ${c && c.filing_frequency === 'quarterly' ? '' : 'selected'}>Monthly</option>
            <option value="quarterly" ${c && c.filing_frequency === 'quarterly' ? 'selected' : ''}>Quarterly (QRMP)</option></select></div>
          <div class="form-group"><label for="cf-contact">Contact person</label><input id="cf-contact" class="text-input" maxlength="200" value="${h(c ? c.contact_name : '')}"></div>
          <div class="form-group"><label for="cf-email">Contact email</label><input id="cf-email" type="email" class="text-input" maxlength="254" value="${h(c ? c.contact_email : '')}"></div>
          <div class="form-group"><label for="cf-phone">Contact phone</label><input id="cf-phone" class="text-input" maxlength="30" value="${h(c ? c.contact_phone : '')}"></div>
          <div class="form-group"><label for="cf-assigned">Assigned to</label><select id="cf-assigned" class="select-input" ${dis}>${userOptions(c ? c.assigned_to : null)}</select></div>
        </div>
        <div class="form-group"><label for="cf-notes">Notes</label><textarea id="cf-notes" class="ask-textarea" rows="3" maxlength="5000">${h(c ? c.notes : '')}</textarea></div>
        <button type="submit" class="btn btn-primary">${c ? 'Save changes' : 'Add client'}</button>
      </form>`;
  }

  function readClientForm(isNew) {
    const val = (id) => document.getElementById(id).value.trim();
    const body = {
      contact_name: val('cf-contact') || null,
      contact_email: val('cf-email') || null,
      contact_phone: val('cf-phone') || null,
      notes: val('cf-notes') || null,
    };
    if (can('manage_clients')) {
      Object.assign(body, {
        name: val('cf-name'),
        trade_name: val('cf-trade') || null,
        filing_frequency: val('cf-freq'),
        tan: val('cf-tan') || (isNew ? null : ''),
        assigned_to: val('cf-assigned') ? Number(val('cf-assigned')) : null,
      });
    }
    if (isNew) { body.gstin = val('cf-gstin'); body.country = val('cf-country'); }
    return body;
  }

  function openNewClient() {
    openDrawer('Add client', 'CLIENT', clientForm(null));
    document.getElementById('cf-country').addEventListener('change', (e) => {
      const ae = e.target.value === 'AE';
      document.getElementById('cf-gstin-label').textContent = ae ? 'TRN' : 'GSTIN';
      document.getElementById('cf-gstin').placeholder = ae ? '100123456700003' : '29ABCCE1234F1ZY';
      document.getElementById('cf-tan-group').hidden = ae;
      if (ae) document.getElementById('cf-tan').value = '';
    });
    document.getElementById('client-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await api('/clients', { method: 'POST', json: readClientForm(true) });
        closeDrawer();
        toast('Client added.');
        await loadClientOptions();
        renderClients();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  async function openClient(id) {
    const d = await api(`/clients/${id}`);
    const c = d.client;
    const open = d.tasks.filter((t) => t.status !== 'done');
    openDrawer(c.name, `${c.country === 'AE' ? 'TRN' : 'GSTIN'} ${c.gstin}`, `
      <div class="ws-drawer-actions">
        <button type="button" class="btn btn-secondary" id="cl-use">Work on this client</button>
        <button type="button" class="btn btn-secondary" id="cl-task">New task</button>
        ${can('manage_clients') ? `<button type="button" class="btn btn-outline" id="cl-archive">${c.is_active ? 'Archive' : 'Restore'}</button>` : ''}
      </div>
      ${clientForm(c)}
      <h4 class="panel-subtitle ws-mt">People on this client</h4>
      <div class="ws-people">
        ${c.assigned_to
          ? `<span class="ws-chip"><span class="avatar avatar-sm">${h(initials(userName(c.assigned_to)))}</span>${h(userName(c.assigned_to))} <em>lead</em></span>`
          : '<span class="ws-chip ws-chip-empty">No lead assigned</span>'}
        ${d.members.map((uid) => `<span class="ws-chip"><span class="avatar avatar-sm">${h(initials(userName(uid)))}</span>${h(userName(uid) || 'Former member')}${can('manage_clients') ? ` <button type="button" class="ws-chip-x" data-member-del="${uid}" aria-label="Remove">&times;</button>` : ''}</span>`).join('')}
      </div>
      ${can('manage_clients') ? `<div class="ws-member-add"><select id="cl-member-select" class="select-input">
        <option value="">Add a team member...</option>
        ${ws.users.filter((u) => u.is_active && u.id !== c.assigned_to && !d.members.includes(u.id)).map((u) => `<option value="${u.id}">${h(u.full_name)}</option>`).join('')}
      </select></div>` : ''}
      <h4 class="panel-subtitle ws-mt">Open tasks (${open.length})</h4>
      <div id="cl-tasks">${taskRowsCompact(open)}</div>
      <h4 class="panel-subtitle ws-mt">Client history</h4>
      <div class="ws-feed">${feed(d.activity)}</div>`);
    bindTaskLinks(document.getElementById('cl-tasks'));
    document.getElementById('client-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await api(`/clients/${id}`, { method: 'PATCH', json: readClientForm(false) });
        toast('Client saved.');
        await loadClientOptions();
        renderClients();
      } catch (err) { toast(err.message, 'error'); }
    });
    document.getElementById('cl-use').addEventListener('click', () => {
      localStorage.setItem(CLIENT_KEY, String(id));
      document.getElementById('client-context-select').value = String(id);
      closeDrawer();
      toast(`Now working for ${c.name}. Research, ITC reconciliation and invoice validation results are filed under this client.`);
      goto('tab-reconcile');
    });
    document.getElementById('cl-task').addEventListener('click', () => openNewTask(id));
    const memberSel = document.getElementById('cl-member-select');
    if (memberSel) memberSel.addEventListener('change', async () => {
      if (!memberSel.value) return;
      try { await api(`/clients/${id}/members`, { method: 'POST', json: { user_id: Number(memberSel.value) } }); toast('Member added.'); openClient(id); } catch (err) { toast(err.message, 'error'); }
    });
    document.querySelectorAll('[data-member-del]').forEach((b) => b.addEventListener('click', async () => {
      try { await api(`/clients/${id}/members/${b.dataset.memberDel}`, { method: 'DELETE' }); toast('Member removed.'); openClient(id); } catch (err) { toast(err.message, 'error'); }
    }));
    const arch = document.getElementById('cl-archive');
    if (arch) arch.addEventListener('click', async () => {
      try {
        await api(`/clients/${id}`, { method: 'PATCH', json: { is_active: !c.is_active } });
        closeDrawer();
        toast(c.is_active ? 'Client archived.' : 'Client restored.');
        await loadClientOptions();
        renderClients();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  async function importClients(file) {
    const form = new FormData();
    form.append('file', file);
    try {
      const r = await api('/clients/import', { method: 'POST', body: form });
      const errs = r.errors.map((e) => `<li>Line ${h(e.line)}: ${h(e.error)}</li>`).join('');
      openDrawer('Import finished', 'CLIENTS', `
        <p><strong>${r.created}</strong> clients added.</p>
        ${errs ? `<div class="alert alert-warning">Some rows were skipped:</div><ul class="ws-list">${errs}</ul>` : ''}`);
      await loadClientOptions();
      renderClients();
    } catch (err) { toast(err.message, 'error'); }
  }

  // ------------------------------------------------------------------- team

  async function renderTeam() {
    await loadUsers();
    const org = await api('/org');
    document.getElementById('team-seats').textContent = org.seat_limit
      ? `${org.seats_used} of ${org.seat_limit} seats in use. Deactivated members do not use a seat.`
      : `${org.seats_used} active members. Your plan has unlimited seats.`;
    const scopeBox = document.getElementById('team-scope');
    scopeBox.classList.toggle('hidden', !can('manage_firm'));
    document.getElementById('team-scope-select').value = org.staff_client_scope || 'all';
    document.getElementById('team-2fa-select').value = String(!!org.require_2fa);
    const privacy = document.getElementById('data-privacy-card');
    privacy.classList.toggle('hidden', !can('manage_firm'));
    ws.org = org;
    const days = ws.me.retention_defaults || {};
    document.getElementById('retention-default').textContent =
      `Platform default (${days.activity ? `${days.activity} days` : 'forever'})`;
    const sel = document.getElementById('retention-select');
    const value = String(org.retention_days || 0);
    if (![...sel.options].some((o) => o.value === value)) sel.add(new Option(`${value} days`, value));
    sel.value = value;
    const admin = can('manage_team');
    const meId = ws.me.user.id;
    const table = document.getElementById('team-table');
    table.innerHTML = `
      <thead><tr><th>Member</th><th>Email</th><th>Role</th><th>Open tasks</th><th>Last sign-in</th><th>Status</th>${admin ? '<th></th>' : ''}</tr></thead>
      <tbody>${ws.users.map((u) => `
        <tr class="${u.is_active ? '' : 'ws-muted'}">
          <td><span class="ws-person"><span class="avatar avatar-sm">${h(initials(u.full_name))}</span>${h(u.full_name)}${u.id === meId ? ' <span class="badge badge-gray">You</span>' : ''}</span></td>
          <td>${h(u.email)}</td>
          <td>${admin && u.id !== meId
            ? `<select class="select-input ws-inline-select" data-role="${u.id}">${Object.entries(ROLE_LABEL).map(([k, v]) => `<option value="${k}" ${k === u.role ? 'selected' : ''}>${v}</option>`).join('')}</select>`
            : ROLE_LABEL[u.role]}</td>
          <td>${u.open_tasks}${u.overdue_tasks ? ` <span class="badge badge-red">${u.overdue_tasks} overdue</span>` : ''}</td>
          <td>${u.last_login_at ? fmtWhen(u.last_login_at) : '<span class="ws-task-sub">Never</span>'}</td>
          <td>${u.is_active ? (u.must_change_password ? '<span class="badge badge-amber">Invited</span>' : '<span class="badge badge-green">Active</span>') : '<span class="badge badge-gray">Deactivated</span>'}${u.totp_enabled ? ' <span class="badge badge-indigo">2FA</span>' : ''}</td>
          ${admin ? `<td class="ws-actions">${u.id === meId ? '' : `
            ${ws.config.email_enabled && u.is_active ? `<button type="button" class="text-link" data-invite="${u.id}">Email sign-in link</button>` : ''}
            <button type="button" class="text-link" data-reset="${u.id}">Reset password</button>
            ${u.totp_enabled ? `<button type="button" class="text-link" data-reset2fa="${u.id}">Reset 2FA</button>` : ''}
            <button type="button" class="text-link" data-toggle="${u.id}" data-active="${u.is_active}">${u.is_active ? 'Deactivate' : 'Reactivate'}</button>
            ${!u.is_active && u.role !== 'owner' && !u.email.endsWith('@erased.invalid') ? `<button type="button" class="text-link ws-danger-link" data-erase="${u.id}">Erase data</button>` : ''}`}</td>` : ''}
        </tr>`).join('')}</tbody>`;
    table.querySelectorAll('[data-role]').forEach((sel) => sel.addEventListener('change', async () => {
      try { await api(`/org/users/${sel.dataset.role}`, { method: 'PATCH', json: { role: sel.value } }); toast('Role changed.'); } catch (err) { toast(err.message, 'error'); }
      renderTeam();
    }));
    table.querySelectorAll('[data-toggle]').forEach((b) => b.addEventListener('click', async () => {
      const active = b.dataset.active === 'true';
      if (active && !confirm('Deactivate this member? They are signed out at once and their seat is freed.')) return;
      try { await api(`/org/users/${b.dataset.toggle}`, { method: 'PATCH', json: { is_active: !active } }); toast(active ? 'Member deactivated.' : 'Member reactivated.'); } catch (err) { toast(err.message, 'error'); }
      renderTeam();
    }));
    table.querySelectorAll('[data-invite]').forEach((b) => b.addEventListener('click', async () => {
      try {
        await api(`/org/users/${b.dataset.invite}/send-invite`, { method: 'POST' });
        toast('Sign-in link emailed.');
      } catch (err) { toast(err.message, 'error'); }
    }));
    table.querySelectorAll('[data-erase]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Erase this former member\'s name, email and sign-in for good? Their tasks and history stay with the firm as "Former member". This cannot be undone.')) return;
      try { await api(`/org/users/${b.dataset.erase}/erase`, { method: 'POST' }); toast('Personal data erased.'); } catch (err) { toast(err.message, 'error'); }
      renderTeam();
    }));
    table.querySelectorAll('[data-reset2fa]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Turn off two-factor sign-in for this member (lost phone)? They are signed out everywhere.')) return;
      try { await api(`/org/users/${b.dataset.reset2fa}/reset-2fa`, { method: 'POST' }); toast('Two-factor sign-in reset.'); } catch (err) { toast(err.message, 'error'); }
      renderTeam();
    }));
    table.querySelectorAll('[data-reset]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Give this member a new one-time password? They are signed out everywhere.')) return;
      try {
        const r = await api(`/org/users/${b.dataset.reset}/reset-password`, { method: 'POST' });
        showCredentials([r]);
      } catch (err) { toast(err.message, 'error'); }
    }));
  }

  function showCredentials(created) {
    const anyPassword = created.some((c) => c.temporary_password);
    openDrawer(anyPassword ? 'Share these sign-in details' : 'Invites sent', anyPassword ? 'ONE-TIME' : 'EMAIL', `
      ${anyPassword
        ? '<div class="alert alert-warning">One-time passwords are shown only now. Share each one privately; the member must choose a new password at first sign-in.</div>'
        : '<div class="alert alert-success">Each member got an email with a link to choose their password.</div>'}
      <div class="table-wrapper"><table class="data-table">
        <thead><tr><th>Member</th><th>Email</th><th>How they sign in</th></tr></thead>
        <tbody>${created.map((c) => `<tr><td>${h(c.user.full_name)}</td><td>${h(c.user.email)}</td><td>${
          c.invite_sent ? 'Invite link emailed'
            : c.temporary_password ? `One-time password: <code>${h(c.temporary_password)}</code>`
              : 'Password set by admin'}</td></tr>`).join('')}</tbody>
      </table></div>
      <p class="section-desc ws-mt">Sign-in page: <code>${h(window.location.origin)}/ui</code></p>`);
  }

  function openNewUser() {
    const owner = ws.me.user.role === 'owner';
    openDrawer('Add employee', 'TEAM', `
      <form id="nu-form" class="ws-form">
        <div class="form-group"><label for="nu-name">Full name</label><input id="nu-name" class="text-input" required minlength="2" maxlength="200"></div>
        <div class="form-group"><label for="nu-email">Work email</label><input id="nu-email" type="email" class="text-input" required></div>
        <div class="form-group"><label for="nu-role">Role</label><select id="nu-role" class="select-input">
          <option value="staff">Staff: works on own tasks and clients</option>
          <option value="manager">Manager: manages clients, assigns and reviews tasks</option>
          ${owner ? '<option value="admin">Admin: also manages the team</option><option value="owner">Owner: full control</option>' : ''}
        </select></div>
        <p class="section-desc">${ws.config.email_enabled
          ? 'They get an email with a link to choose their password.'
          : 'A one-time password is generated. You will see it once, to share with the employee.'}</p>
        <button type="submit" class="btn btn-primary">Add employee</button>
      </form>`);
    document.getElementById('nu-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const r = await api('/org/users', {
          method: 'POST',
          json: { full_name: document.getElementById('nu-name').value, email: document.getElementById('nu-email').value, role: document.getElementById('nu-role').value },
        });
        showCredentials([r]);
        renderTeam();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  function openBulkUsers() {
    openDrawer('Add many employees', 'TEAM', `
      <p class="section-desc">One employee per line: <code>Full name, email, role</code>. Role is optional (staff, manager${ws.me.user.role === 'owner' ? ', admin, owner' : ''}).</p>
      <form id="bulk-form" class="ws-form">
        <textarea id="bulk-text" class="ask-textarea" rows="10" required placeholder="Ravi Kumar, ravi@firm.in, staff&#10;Meena Iyer, meena@firm.in, manager"></textarea>
        <button type="submit" class="btn btn-primary">Add all</button>
      </form>`);
    document.getElementById('bulk-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const rows = document.getElementById('bulk-text').value.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
        const [full_name, email, role] = l.split(',').map((x) => (x || '').trim());
        return { full_name, email, role: (role || 'staff').toLowerCase() };
      });
      try {
        const r = await api('/org/users/bulk', { method: 'POST', json: rows });
        showCredentials(r.created);
        if (r.errors.length) toast(`${r.errors.length} rows skipped: ${r.errors.map((x) => `${x.email}: ${x.error}`).join('; ')}`, 'error');
        renderTeam();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  // ------------------------------------------------------------- rate list

  async function renderRates() {
    const q = document.getElementById('rate-search').value.trim();
    const rates = await api(`/rates${q ? `?q=${encodeURIComponent(q)}` : ''}`);
    const mgr = can('manage_clients');
    const table = document.getElementById('rates-table');
    table.innerHTML = `
      <thead><tr><th>HSN / SAC</th><th>Description</th><th>Rate</th><th>From</th><th>To</th><th>Source</th>${mgr ? '<th></th>' : ''}</tr></thead>
      <tbody>${rates.length ? rates.map((r) => `<tr>
        <td><code>${h(r.code)}</code></td><td>${h(r.description || '')}</td>
        <td class="font-bold">${h(Number(r.rate))}%</td><td>${fmtDate(r.effective_from)}</td><td>${r.effective_to ? fmtDate(r.effective_to) : 'In force'}</td>
        <td>${h(r.source || '')}</td>
        ${mgr ? `<td><button type="button" class="text-link" data-rate-del="${r.id}">Remove</button></td>` : ''}</tr>`).join('')
        : `<tr><td colspan="7" class="ws-empty">No rates yet.${mgr ? ' Add the codes your clients use, or import a CSV (code, rate, description, effective_from, effective_to, source).' : ''}</td></tr>`}
      </tbody>`;
    table.querySelectorAll('[data-rate-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('Remove this rate from the list?')) return;
      try { await api(`/rates/${b.dataset.rateDel}`, { method: 'DELETE' }); renderRates(); } catch (err) { toast(err.message, 'error'); }
    }));
  }

  function openNewRate() {
    openDrawer('Add HSN / SAC rate', 'RATE LIST', `
      <form id="rate-form" class="ws-form">
        <div class="form-grid">
          <div class="form-group"><label for="rf-code">HSN / SAC (2 to 8 digits)</label><input id="rf-code" class="text-input" required maxlength="12"></div>
          <div class="form-group"><label for="rf-rate">Total GST rate %</label><input id="rf-rate" type="number" class="number-input" required min="0" max="100" step="0.01"></div>
          <div class="form-group"><label for="rf-from">In force from (optional)</label><input id="rf-from" type="date" class="date-input"></div>
          <div class="form-group"><label for="rf-to">In force until (optional)</label><input id="rf-to" type="date" class="date-input"></div>
        </div>
        <div class="form-group"><label for="rf-desc">Description</label><input id="rf-desc" class="text-input" maxlength="300"></div>
        <div class="form-group"><label for="rf-source">Source (e.g. notification number)</label><input id="rf-source" class="text-input" maxlength="300"></div>
        <button type="submit" class="btn btn-primary">Add rate</button>
      </form>`);
    document.getElementById('rate-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const val = (id) => document.getElementById(id).value.trim() || null;
      try {
        await api('/rates', { method: 'POST', json: {
          code: val('rf-code'), rate: val('rf-rate'), description: val('rf-desc'),
          effective_from: val('rf-from'), effective_to: val('rf-to'), source: val('rf-source'),
        } });
        closeDrawer();
        toast('Rate added.');
        renderRates();
      } catch (err) { toast(err.message, 'error'); }
    });
  }

  async function importRates(file) {
    const form = new FormData();
    form.append('file', file);
    try {
      const r = await api('/rates/import', { method: 'POST', body: form });
      toast(`${r.created} rates added${r.errors.length ? `, ${r.errors.length} rows skipped (${r.errors.slice(0, 3).map((e) => `line ${e.line}: ${e.error}`).join('; ')})` : ''}.`, r.errors.length ? 'error' : '');
      renderRates();
    } catch (err) { toast(err.message, 'error'); }
  }

  // --------------------------------------------------------------- activity

  async function renderActivity() {
    const kind = document.getElementById('activity-filter-kind').value;
    const items = await api(`/activity?limit=200${kind ? `&kind=${encodeURIComponent(kind)}` : ''}`);
    document.getElementById('activity-scope').textContent = can('view_all_activity')
      ? 'Everything your firm did: sign-ins, tool runs, client and task changes. Invoice contents are never stored.'
      : 'Your own activity. Managers see the whole firm.';
    document.getElementById('activity-list').innerHTML = feed(items);
  }

  // ------------------------------------------------------------------- boot

  function bindWorkspace() {
    document.getElementById('btn-new-task').addEventListener('click', () => openNewTask(null));
    document.getElementById('btn-generate-tasks').addEventListener('click', openGenerate);
    ['task-filter-assignee', 'task-filter-status', 'task-filter-overdue'].forEach((id) =>
      document.getElementById(id).addEventListener('change', () => renderTasks().catch((e) => toast(e.message, 'error'))));
    let searchTimer;
    document.getElementById('client-search').addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => renderClients().catch((e) => toast(e.message, 'error')), 250);
    });
    document.getElementById('client-filter-assigned').addEventListener('change', () => renderClients());
    document.getElementById('btn-new-client').addEventListener('click', openNewClient);
    const input = document.getElementById('input-import-clients');
    document.getElementById('btn-import-clients').addEventListener('click', () => input.click());
    input.addEventListener('change', () => { if (input.files[0]) importClients(input.files[0]); input.value = ''; });
    document.getElementById('btn-new-user').addEventListener('click', openNewUser);
    document.getElementById('team-scope-select').addEventListener('change', async (e) => {
      try {
        await api('/org', { method: 'PATCH', json: { staff_client_scope: e.target.value } });
        toast(e.target.value === 'assigned'
          ? 'Staff now see only the clients they lead or are added to.'
          : 'Staff now see all of the firm\'s clients.');
      } catch (err) { toast(err.message, 'error'); renderTeam(); }
    });
    document.getElementById('team-2fa-select').addEventListener('change', async (e) => {
      try {
        await api('/org', { method: 'PATCH', json: { require_2fa: e.target.value === 'true' } });
        toast(e.target.value === 'true'
          ? 'Every member must now turn on two-factor sign-in.'
          : 'Two-factor sign-in is now optional.');
      } catch (err) { toast(err.message, 'error'); renderTeam(); }
    });
    document.getElementById('btn-test-email').addEventListener('click', async (e) => {
      e.target.disabled = true;
      try {
        const r = await api('/org/test-email', { method: 'POST' });
        toast(r.detail, r.sent ? undefined : 'error');
      } catch (err) { toast(err.message, 'error'); } finally { e.target.disabled = false; }
    });
    document.getElementById('btn-bulk-users').addEventListener('click', openBulkUsers);
    document.getElementById('retention-select').addEventListener('change', async (e) => {
      try {
        await api('/org/retention', { method: 'PUT', json: { retention_days: Number(e.target.value) } });
        toast('Retention period saved. Older history is removed overnight.');
      } catch (err) { toast(err.message, 'error'); renderTeam(); }
    });
    document.getElementById('btn-export-firm').addEventListener('click', async () => {
      try {
        const res = await fetch('/org/export');
        if (!res.ok) throw new Error(`Export failed (${res.status})`);
        const blob = await res.blob();
        const name = (res.headers.get('content-disposition') || '').match(/filename="([^"]+)"/);
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = name ? name[1] : 'firm-export.json';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      } catch (err) { toast(err.message, 'error'); }
    });
    document.getElementById('btn-delete-firm').addEventListener('click', openDeleteFirm);
    document.querySelectorAll('[data-pview]').forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.pview === 'users') ws.puFirm = null;
      platformView(b.dataset.pview);
    }));
    let puTimer;
    document.getElementById('pu-search').addEventListener('input', () => {
      clearTimeout(puTimer);
      puTimer = setTimeout(() => renderPlatformUsers().catch((err) => toast(err.message, 'error')), 250);
    });
    document.getElementById('pu-status').addEventListener('change', () => renderPlatformUsers().catch((err) => toast(err.message, 'error')));
    let platformTimer;
    document.getElementById('platform-search').addEventListener('input', () => {
      clearTimeout(platformTimer);
      platformTimer = setTimeout(() => renderPlatform().catch((err) => toast(err.message, 'error')), 250);
    });
    document.getElementById('activity-filter-kind').addEventListener('change', () => renderActivity());
    document.getElementById('btn-new-rate').addEventListener('click', openNewRate);
    const rateInput = document.getElementById('input-import-rates');
    document.getElementById('btn-import-rates').addEventListener('click', () => rateInput.click());
    rateInput.addEventListener('change', () => { if (rateInput.files[0]) importRates(rateInput.files[0]); rateInput.value = ''; });
    let rateTimer;
    document.getElementById('rate-search').addEventListener('input', () => {
      clearTimeout(rateTimer);
      rateTimer = setTimeout(() => renderRates().catch((e) => toast(e.message, 'error')), 250);
    });
  }

  // Shared with notices.js (M13).
  window.gstcWs = { ws, api, h, fmtDate, toast, can, userOptions, userName, goto };

  async function boot() {
    bindAuth();
    bindTabs();
    bindWorkspace();
    try { ws.config = await api('/auth/config'); } catch (_) { ws.config = { auth_required: true, allow_signup: true }; }
    if (!ws.config.allow_signup) document.getElementById('auth-signup-tab').classList.add('hidden');
    document.getElementById('auth-forgot-link').classList.toggle('hidden', !ws.config.email_enabled);
    const ssoList = ws.config.sso_providers || [];
    ssoList.forEach((p) => { const b = document.getElementById(`sso-${p}`); if (b) b.classList.remove('hidden'); });
    document.getElementById('sso-buttons').classList.toggle('hidden', ssoList.length === 0);
    // Back from Google or Microsoft (/auth/sso/.../callback).
    const back = window.location.hash.match(/^#(signedin|mfa=([A-Za-z0-9_\-.]+)|sso-error=([a-z-]+))$/);
    if (back) {
      history.replaceState(null, '', window.location.pathname + window.location.search);
      if (back[1] === 'signedin') {
        markSignedIn();
      } else if (back[2]) {
        ws.mfaToken = back[2];
        setAuthMode('mfa');
        showAuth();
        document.getElementById('mfa-code').focus();
        return;
      } else {
        setAuthMode('login');
        showAuth(SSO_ERRORS[back[3]] || SSO_ERRORS.failed);
        return;
      }
    }
    const m = window.location.hash.match(/^#setpw=([A-Za-z0-9_\-.]+)$/);
    if (m) {
      // An invite or reset link from an email: choose a password first.
      ws.setpwToken = m[1];
      localStorage.removeItem(TOKEN_KEY);
      setAuthMode('setpw');
      showAuth();
      return;
    }
    // Links from the landing page: /ui/#signup and /ui/#login open that form.
    const authFromHash = () => {
      const h = window.location.hash;
      const mode = h === '#signup' && ws.config.allow_signup ? 'signup'
        : (h === '#login' || h === '#signup') ? 'login' : null;
      if (mode) history.replaceState(null, '', window.location.pathname + window.location.search);
      return mode;
    };
    const wanted = authFromHash();
    window.addEventListener('hashchange', () => {
      const mode = authFromHash();
      if (mode && !token()) { setAuthMode(mode); showAuth(); }
    });
    document.getElementById('auth-close').classList.toggle('hidden', !!ws.config.auth_required);
    if (token()) {
      await start();
    } else if (ws.config.auth_required) {
      setAuthMode(wanted || 'login');
      showAuth();
    } else {
      if (wanted) { setAuthMode(wanted); showAuth(); }
      // Anonymous mode: tools work without an account; offer sign-in for the workspace.
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.id = 'header-signin';
      btn.className = 'btn btn-secondary';
      btn.textContent = 'Sign in';
      btn.addEventListener('click', () => showAuth());
      document.querySelector('.header-status').prepend(btn);
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
