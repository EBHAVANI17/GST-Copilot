/* GST Copilot admin console (ADR 0048). Hash routes:
   #/overview  #/firms  #/firms/:id[/:tab]  #/users[?q=&firm=]  #/log */
(function () {
  'use strict';

  // ------------------------------------------------------------------ basics
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const content = () => $('#content');
  const state = { me: null, users: null, usersView: null, firms: null, firmsView: null };

  function h(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  }
  function csrf() {
    const m = document.cookie.match(/(?:^|;\s*)gstc_csrf=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }
  async function api(path, opts = {}) {
    const init = { method: opts.method || 'GET', headers: {}, credentials: 'same-origin' };
    if (init.method !== 'GET' && csrf()) init.headers['X-CSRF-Token'] = csrf();
    if (opts.json !== undefined) {
      init.headers['content-type'] = 'application/json';
      init.body = JSON.stringify(opts.json);
    } else if (opts.body) {
      init.body = opts.body; // FormData: the browser sets the multipart type
    }
    const res = await fetch(path, init);
    if (res.status === 204) return null;
    let data = null;
    try { data = await res.json(); } catch (_) { data = null; }
    if (!res.ok) {
      let d = data && data.detail;
      if (Array.isArray(d)) d = d.map((x) => x.msg).join('; ');
      const err = new Error(d || `Request failed (${res.status})`);
      err.status = res.status;
      throw err;
    }
    return data;
  }
  function when(iso) {
    if (!iso) return '';
    const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`);
    const s = Math.round((Date.now() - d.getTime()) / 1000);
    if (s < -60) { // the future: a scheduled retry
      const m = Math.round(-s / 60);
      return m < 60 ? `in ${m} min` : `in ${Math.round(m / 60)} h`;
    }
    if (s < 60) return 'just now';
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min ago`;
    const hr = Math.round(m / 60);
    if (hr < 24) return `${hr} h ago`;
    const days = Math.round(hr / 24);
    if (days < 30) return `${days} d ago`;
    return date(iso);
  }
  function date(iso) {
    if (!iso) return '';
    const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
    return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  }
  const num = (n) => Number(n || 0).toLocaleString('en-IN');
  const ROLE = { staff: 'Staff', manager: 'Manager', admin: 'Admin', owner: 'Owner' };
  const AVATAR = ['#3F7A36', '#2F5E9E', '#9A5F2E', '#7A4C9E', '#0F766E', '#A23B53', '#5B6B2E', '#B45309'];
  function avatar(name, cls = '') {
    const parts = String(name || '?').trim().split(/\s+/);
    const ini = ((parts[0] || '?')[0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
    let hash = 0;
    for (const ch of String(name)) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
    return `<span class="avatar ${cls}" style="background:${AVATAR[hash % AVATAR.length]}" aria-hidden="true">${h(ini)}</span>`;
  }
  const ICON = {
    chevron: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>',
    download: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/></svg>',
    check: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>',
    x: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    copy: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/></svg>',
    refresh: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>',
  };

  function toast(msg, kind) {
    const el = document.createElement('div');
    el.className = `toast ${kind || ''}`;
    el.textContent = msg;
    $('#toasts').appendChild(el);
    setTimeout(() => el.remove(), kind === 'error' ? 6000 : 3200);
  }

  function confirmBox(title, bodyHtml, okLabel = 'Confirm', danger = false) {
    const dlg = $('#dialog');
    $('#dialog-title').textContent = title;
    $('#dialog-body').innerHTML = bodyHtml;
    const ok = $('#dialog-ok');
    ok.textContent = okLabel;
    ok.className = `btn ${danger ? 'btn-danger solid' : 'btn-primary'}`;
    dlg.returnValue = 'cancel';
    dlg.showModal();
    ok.focus();
    return new Promise((resolve) => {
      dlg.addEventListener('close', () => resolve(dlg.returnValue === 'ok'), { once: true });
    });
  }

  function downloadCsv(name, header, rows) {
    const cell = (v) => {
      const s = String(v == null ? '' : v);
      const safe = /^[=+\-@\t\r]/.test(s) ? `'${s}` : s; // no formulas when opened in a spreadsheet
      return /[",\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
    };
    const text = [header, ...rows].map((r) => r.map(cell).join(',')).join('\r\n');
    const url = URL.createObjectURL(new Blob([`\ufeff${text}`], { type: 'text/csv' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: name });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function sortBy(list, key, dir) {
    const f = dir === 'desc' ? -1 : 1;
    return [...list].sort((a, b) => {
      let x = a[key];
      let y = b[key];
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      if (typeof x === 'string') { x = x.toLowerCase(); y = String(y).toLowerCase(); }
      return x < y ? -f : x > y ? f : 0;
    });
  }
  function th(label, key, sort, extra = '') {
    if (!key) return `<th class="${extra}">${label}</th>`;
    const on = sort.key === key;
    const arrow = on ? (sort.dir === 'asc' ? '&#9650;' : '&#9660;') : '';
    return `<th class="sortable ${extra}" data-sort="${key}" aria-sort="${on ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}">${label}<span class="arrow">${arrow}</span></th>`;
  }
  function bindSort(root, sort, rerender) {
    $$('[data-sort]', root).forEach((el) => el.addEventListener('click', () => {
      const k = el.dataset.sort;
      if (sort.key === k) sort.dir = sort.dir === 'asc' ? 'desc' : 'asc';
      else { sort.key = k; sort.dir = 'asc'; }
      rerender();
    }));
  }

  // ------------------------------------------------------------------ chrome
  function setCrumbs(items) {
    $('#crumbs').innerHTML = items.map((c, i) => (i < items.length - 1
      ? `<a href="${c.href}">${h(c.label)}</a><span class="sep">/</span>`
      : `<span class="here">${h(c.label)}</span>`)).join('');
    document.title = `${items[items.length - 1].label} - Admin console - GST Copilot`;
  }
  function setNav(route) {
    $$('.nav-item[data-route]').forEach((a) => a.classList.toggle('active', a.dataset.route === route));
    $('#sidebar').classList.toggle('open', false);
    if ($('#side-scrim')) $('#side-scrim').hidden = true;
  }
  function skeleton() {
    content().innerHTML = `
      <div class="page-head"><div><div class="skel" style="width:220px;height:26px"></div>
      <div class="skel" style="width:360px;height:14px;margin-top:10px"></div></div></div>
      <div class="grid kpis">${'<div class="card kpi"><div class="skel" style="height:62px"></div></div>'.repeat(4)}</div>
      <div class="card"><div class="skel" style="height:280px;margin:16px"></div></div>`;
  }

  // ------------------------------------------------------------------ panel
  function openPanel(kicker, title, bodyHtml) {
    $('#panel-kicker').textContent = kicker;
    $('#panel-title').textContent = title;
    $('#panel-body').innerHTML = bodyHtml;
    $('#panel').hidden = false;
    $('#scrim').hidden = false;
    $('#panel-close').focus();
  }
  function closePanel() {
    $('#panel').hidden = true;
    $('#scrim').hidden = true;
  }

  // ------------------------------------------------------------------ users data
  function userStatus(u) {
    if (!u.is_active) return { key: 'deactivated', html: '<span class="pill">Deactivated</span>' };
    if (!u.firm_active) return { key: 'firm_off', html: '<span class="pill">Firm deactivated</span>' };
    if (u.locked) return { key: 'locked', html: '<span class="pill bad">Locked out</span>' };
    if (!u.last_login_at) return { key: 'never', html: '<span class="pill warn">Invited</span>' };
    return { key: 'active', html: '<span class="pill ok">Active</span>' };
  }
  function signInTags(u) {
    const t = ['Password'];
    if (u.totp_enabled) t.push('2FA');
    if (u.email_verified === false) t.push('Email not confirmed');
    u.sign_in_with.forEach((p) => t.push(p === 'google' ? 'Google' : 'Microsoft'));
    return `<div class="tags">${t.map((x) => `<span class="tag">${x}</span>`).join('')}</div>`;
  }
  async function loadUsers(params = {}) {
    const q = new URLSearchParams({ limit: '1000', ...params });
    return api(`/platform/users?${q}`);
  }

  // ------------------------------------------------------------------ user panel
  function openUser(u, onChange) {
    const self = state.me && state.me.user.id === u.id;
    const st = userStatus(u);
    const actions = [
      ['reset-password', 'Reset password', 'Give them a one-time password. Their current one stops working.'],
      u.locked ? ['unlock', 'Unlock sign-in', 'Clear the lockout after too many wrong passwords.'] : null,
      ['sign-out', 'Sign out everywhere', 'End every session on every device.'],
      u.totp_enabled ? ['reset-2fa', 'Turn off two-factor', 'For a lost phone, after you have confirmed who they are.'] : null,
      u.sign_in_with.length ? ['unlink-sign-in', 'Remove Google / Microsoft sign-in', 'They can link again by signing in with it.'] : null,
      u.is_active
        ? ['deactivate', 'Deactivate user', 'Signs them out and blocks sign-in. Their work stays.', true]
        : ['reactivate', 'Reactivate user', 'They can sign in again.'],
    ].filter(Boolean);
    openPanel('User', u.full_name, `
      <div class="who">${avatar(u.full_name, 'lg')}<div><div class="nm">${h(u.email)}</div>
        <div class="em" style="margin-top:4px">${st.html}</div></div></div>
      <section>
        <h3 class="section-title">Details</h3>
        <dl class="props">
          <dt>Firm</dt><dd><a class="link" href="#/firms/${u.firm_id}">${h(u.firm_name)}</a>${u.firm_active ? '' : ' <span class="pill plain">deactivated</span>'}</dd>
          <dt>Role</dt><dd>${self ? h(ROLE[u.role]) : `<select class="field" id="u-role" aria-label="Role">${Object.entries(ROLE).map(([k, v]) => `<option value="${k}" ${k === u.role ? 'selected' : ''}>${v}</option>`).join('')}</select>`}</dd>
          <dt>Sign-in</dt><dd>${signInTags(u)}</dd>
          <dt>Last sign-in</dt><dd>${u.last_login_at ? `${when(u.last_login_at)} <span class="dim">(${date(u.last_login_at)})</span>` : 'Never'}</dd>
          <dt>Joined</dt><dd>${date(u.created_at)}</dd>
          <dt>Password</dt><dd>${u.must_change_password ? 'One-time password, not changed yet' : 'Set by the user'}</dd>
        </dl>
      </section>
      ${self ? '<div class="callout">This is your own account. Change it from the account menu in your workspace.</div>' : `
      <section>
        <h3 class="section-title">Actions</h3>
        <div class="actions-list">${actions.map(([k, t, d, danger]) => `
          <button type="button" class="action ${danger ? 'danger' : ''}" data-act="${k}">
            <span><span class="a-t">${t}</span><br><span class="a-d">${d}</span></span>${ICON.chevron}
          </button>`).join('')}</div>
        <div id="u-result"></div>
      </section>
      <p class="dim" style="font-size:12.5px;margin:0">Every action here is recorded in ${h(u.firm_name)}'s activity trail and in the Admin log.</p>`}`);
    if (self) return;

    const refresh = async (fresh, msg) => {
      toast(msg);
      if (onChange) await onChange();
      openUser(fresh, onChange);
    };
    $('#u-role').addEventListener('change', async (e) => {
      const role = e.target.value;
      const ok = await confirmBox('Change role?', `${h(u.full_name)} becomes <b>${ROLE[role]}</b> in ${h(u.firm_name)}. They are signed out so the new rights apply at once.`, 'Change role');
      if (!ok) { e.target.value = u.role; return; }
      try {
        await refresh(await api(`/platform/users/${u.id}`, { method: 'PATCH', json: { role } }), `Role changed to ${ROLE[role]}.`);
      } catch (err) { toast(err.message, 'error'); e.target.value = u.role; }
    });
    const ASK = {
      'reset-password': ['Reset password?', `${h(u.full_name)} gets a one-time password to choose a new one. Their current password stops working and they are signed out.`, 'Reset password'],
      'sign-out': ['Sign out everywhere?', `Every session of ${h(u.full_name)} ends at once.`, 'Sign out'],
      'reset-2fa': ['Turn off two-factor?', `Do this only after confirming you are talking to ${h(u.full_name)}. They can sign in with their password alone until they turn it on again.`, 'Turn off', true],
      'unlink-sign-in': ['Remove Google / Microsoft sign-in?', `${h(u.full_name)} keeps their password.`, 'Remove'],
      deactivate: ['Deactivate user?', `${h(u.full_name)} is signed out and cannot sign in. Their tasks and history stay in ${h(u.firm_name)}.`, 'Deactivate', true],
    };
    $$('[data-act]').forEach((b) => b.addEventListener('click', async () => {
      const act = b.dataset.act;
      if (ASK[act] && !(await confirmBox(...ASK[act]))) return;
      b.disabled = true;
      try {
        if (act === 'reset-password') {
          const r = await api(`/platform/users/${u.id}/reset-password`, { method: 'POST' });
          if (onChange) await onChange();
          const box = $('#u-result');
          box.innerHTML = `<div class="callout ok" style="margin-top:12px">One-time password for ${h(u.email)}. Pass it on privately; it is not shown again.
            <div class="secret"><code id="u-secret">${h(r.temporary_password)}</code>
            <button type="button" class="btn btn-sm" id="u-copy">${ICON.copy}Copy</button></div></div>`;
          $('#u-copy').addEventListener('click', async () => {
            try { await navigator.clipboard.writeText(r.temporary_password); toast('Copied.'); } catch (_) { toast('Select the password and copy it.', 'error'); }
          });
          b.disabled = false;
          return;
        }
        const fresh = act === 'deactivate' || act === 'reactivate'
          ? await api(`/platform/users/${u.id}`, { method: 'PATCH', json: { is_active: act === 'reactivate' } })
          : await api(`/platform/users/${u.id}/${act}`, { method: 'POST' });
        await refresh(fresh, {
          deactivate: 'User deactivated.', reactivate: 'User reactivated.', unlock: 'Sign-in unlocked.',
          'sign-out': 'Signed out everywhere.', 'reset-2fa': 'Two-factor turned off.',
          'unlink-sign-in': 'Google / Microsoft sign-in removed.',
        }[act]);
      } catch (err) { toast(err.message, 'error'); b.disabled = false; }
    }));
  }

  // ------------------------------------------------------------------ users table
  function usersTable(root, users, opts) {
    // opts: { sort, page, perPage, selected:Set, selectable, onOpen, rerender, showFirm }
    const sorted = sortBy(users, opts.sort.key, opts.sort.dir);
    const pages = Math.max(1, Math.ceil(sorted.length / opts.perPage));
    opts.page = Math.min(opts.page, pages);
    const slice = sorted.slice((opts.page - 1) * opts.perPage, opts.page * opts.perPage);
    const allOn = slice.length > 0 && slice.every((u) => opts.selected.has(u.id));
    root.innerHTML = sorted.length ? `
      <div class="table-wrap"><table class="data">
        <thead><tr>
          ${opts.selectable ? `<th class="check"><input type="checkbox" id="sel-all" aria-label="Select all on this page" ${allOn ? 'checked' : ''}></th>` : ''}
          ${th('Name', 'full_name', opts.sort)}
          ${opts.showFirm ? th('Firm', 'firm_name', opts.sort) : ''}
          ${th('Role', 'role', opts.sort)}
          <th>Sign-in</th>
          ${th('Last sign-in', 'last_login_at', opts.sort)}
          ${th('Joined', 'created_at', opts.sort)}
          <th>Status</th>
        </tr></thead>
        <tbody>${slice.map((u) => `
          <tr class="click ${opts.selected.has(u.id) ? 'sel' : ''}" data-id="${u.id}">
            ${opts.selectable ? `<td class="check"><input type="checkbox" data-sel="${u.id}" aria-label="Select ${h(u.full_name)}" ${opts.selected.has(u.id) ? 'checked' : ''}></td>` : ''}
            <td><div class="who">${avatar(u.full_name)}<div><div class="nm">${h(u.full_name)}</div><div class="em">${h(u.email)}</div></div></div></td>
            ${opts.showFirm ? `<td><a class="link" href="#/firms/${u.firm_id}" data-stop>${h(u.firm_name)}</a></td>` : ''}
            <td>${h(ROLE[u.role] || u.role)}</td>
            <td>${signInTags(u)}</td>
            <td class="num" title="${h(u.last_login_at || '')}">${u.last_login_at ? when(u.last_login_at) : '<span class="dim">Never</span>'}</td>
            <td class="num">${date(u.created_at)}</td>
            <td>${userStatus(u).html}</td>
          </tr>`).join('')}</tbody>
      </table></div>
      <div class="table-foot">
        <span>${num(sorted.length)} user${sorted.length === 1 ? '' : 's'}${pages > 1 ? `, page ${opts.page} of ${pages}` : ''}</span>
        ${pages > 1 ? `<div class="pager"><button type="button" class="btn btn-sm" data-page="-1" ${opts.page <= 1 ? 'disabled' : ''}>Previous</button><button type="button" class="btn btn-sm" data-page="1" ${opts.page >= pages ? 'disabled' : ''}>Next</button></div>` : ''}
      </div>` : '<div class="empty"><div class="t">No users match</div>Try another search or filter.</div>';
    bindSort(root, opts.sort, opts.rerender);
    $$('[data-page]', root).forEach((b) => b.addEventListener('click', () => { opts.page += Number(b.dataset.page); opts.rerender(); }));
    $$('tbody tr', root).forEach((tr) => tr.addEventListener('click', (e) => {
      if (e.target.closest('[data-stop], input')) return;
      opts.onOpen(users.find((u) => u.id === Number(tr.dataset.id)));
    }));
    if (opts.selectable) {
      $$('[data-sel]', root).forEach((c) => c.addEventListener('change', () => {
        const id = Number(c.dataset.sel);
        if (c.checked) opts.selected.add(id); else opts.selected.delete(id);
        opts.rerender();
      }));
      const all = $('#sel-all', root);
      if (all) all.addEventListener('change', () => {
        slice.forEach((u) => (all.checked ? opts.selected.add(u.id) : opts.selected.delete(u.id)));
        opts.rerender();
      });
    }
  }

  // ------------------------------------------------------------------ pages
  async function pageOverview() {
    setNav('overview');
    setCrumbs([{ label: 'Overview' }]);
    skeleton();
    const [ov, audit] = await Promise.all([api('/platform/overview'), api('/platform/audit?limit=8')]);
    const k = ov.kpis;
    const delta = (now, prev) => {
      if (!prev && !now) return '<span class="dim">no change</span>';
      if (!prev) return `<span class="delta up">+${num(now)}</span> <span>vs previous 30 days</span>`;
      const pct = Math.round(((now - prev) / prev) * 100);
      return `<span class="delta ${pct >= 0 ? 'up' : 'down'}">${pct >= 0 ? '+' : ''}${pct}%</span> <span>vs previous 30 days</span>`;
    };
    const share = (a, b) => (b ? `${Math.round((a / b) * 100)}% of users` : '');
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Overview</h1><p>How your customers are using GST Copilot. Counts only: firms' client data never appears in this console.</p></div>
        <div class="page-actions"><button type="button" class="btn" id="ov-refresh">${ICON.refresh}Refresh</button></div>
      </div>
      <div class="grid kpis">
        <a class="card kpi" href="#/firms"><div class="kpi-label">Firms</div><div class="kpi-value">${num(k.active_firms)}</div><div class="kpi-foot">${num(k.firms - k.active_firms)} deactivated</div></a>
        <div class="card kpi"><div class="kpi-label">New firms, 30 days</div><div class="kpi-value">${num(k.new_firms_30d)}</div><div class="kpi-foot">${delta(k.new_firms_30d, k.new_firms_prev_30d)}</div></div>
        <a class="card kpi" href="#/users"><div class="kpi-label">Users</div><div class="kpi-value">${num(k.users)}</div><div class="kpi-foot">${delta(k.new_users_30d, k.new_users_prev_30d).replace('vs previous 30 days', 'new vs previous 30 days')}</div></a>
        <div class="card kpi"><div class="kpi-label">Active users, 7 days</div><div class="kpi-value">${num(k.active_7d)}</div><div class="kpi-foot">${share(k.active_7d, k.users)}; ${num(k.active_30d)} in 30 days</div></div>
        <div class="card kpi"><div class="kpi-label">Two-factor sign-in</div><div class="kpi-value">${k.users ? Math.round((k.with_2fa / k.users) * 100) : 0}%</div><div class="kpi-foot">${num(k.with_2fa)} of ${num(k.users)} users</div></div>
        <a class="card kpi" href="#/support"><div class="kpi-label">Open support tickets</div><div class="kpi-value">${num(k.open_tickets)}</div><div class="kpi-foot">waiting on you</div></a>
        <div class="card kpi"><div class="kpi-label">Clients managed</div><div class="kpi-value">${num(k.clients)}</div><div class="kpi-foot">${num(k.filings_30d)} filings prepared in 30 days</div></div>
      </div>
      <div class="grid two">
        <section class="card">
          <div class="card-head"><div><h2>Growth</h2><div class="sub">Last 12 weeks</div></div>
            <div class="legend"><span><i style="background:var(--chart-1)"></i>New firms</span><span><i style="background:var(--chart-2)"></i>New users</span><span><i style="background:var(--chart-3);height:3px;border-radius:2px;vertical-align:3px"></i>Weekly active users</span></div></div>
          <div class="card-body"><div id="chart"></div></div>
        </section>
        <section class="card">
          <div class="card-head"><div><h2>Needs attention</h2><div class="sub">Support and account health</div></div></div>
          <div class="card-body">${ov.attention.length ? `<ul class="attention">${ov.attention.map((a) => `
            <li><span class="sev ${a.severity}"></span><div><div class="t">${h(a.title)}</div>
              <div class="items">${a.items.map(h).join(' · ')}${a.count > a.items.length ? ` and ${a.count - a.items.length} more` : ''}</div>
              <div style="margin-top:6px">${({ tickets: '<a class="link" href="#/support?view=overdue">Open the support queue</a>', locked: '<a class="link" href="#/users?status=locked">Review locked users</a>', never: '<a class="link" href="#/users?status=never">Review invited users</a>', owner_2fa: '<a class="link" href="#/users?status=no2fa">Review users without two-factor</a>', seats: '<a class="link" href="#/firms?sort=seats">Review seat use</a>', quiet: '<a class="link" href="#/firms?sort=quiet">Review quiet firms</a>', trials: '<a class="link" href="#/firms?status=trial">Review trials</a>' })[a.kind] || ''}</div>
            </div></li>`).join('')}</ul>` : `<div class="all-clear">${ICON.check}Nothing needs attention right now.</div>`}</div>
        </section>
      </div>
      <section class="card" style="margin-top:16px">
        <div class="card-head"><div><h2>Recent admin actions</h2></div><a class="link" href="#/log">View all</a></div>
        <div class="card-body">${audit.length ? `<ul class="timeline">${audit.map((e) => `
          <li><span class="dot platform"></span><div>${h(e.summary)}<div class="dim" style="font-size:12.5px">${h(e.firm_name)}</div></div><span class="when">${when(e.at)}</span></li>`).join('')}</ul>`
          : '<div class="dim">No admin actions yet.</div>'}</div>
      </section>`;
    $('#ov-refresh').addEventListener('click', () => route());
    const draw = () => drawChart($('#chart'), ov.growth);
    draw();
    window.onresize = () => { clearTimeout(window.__chartT); window.__chartT = setTimeout(draw, 150); };
  }

  function drawChart(el, data) {
    if (!el) return;
    const W = Math.max(320, el.clientWidth || 600);
    const H = 240;
    const pad = { l: 34, r: 10, t: 12, b: 28 };
    const iw = W - pad.l - pad.r;
    const ih = H - pad.t - pad.b;
    const max = Math.max(4, ...data.map((d) => Math.max(d.new_firms, d.new_users, d.active_users)));
    const step = Math.ceil(max / 4);
    const top = step * 4;
    const y = (v) => pad.t + ih - (v / top) * ih;
    const gw = iw / data.length;
    const bw = Math.max(4, Math.min(14, gw / 3.2));
    let svg = '';
    for (let i = 0; i <= 4; i++) {
      const v = step * i;
      svg += `<line class="grid-line" x1="${pad.l}" x2="${W - pad.r}" y1="${y(v)}" y2="${y(v)}"/><text x="${pad.l - 8}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
    }
    const pts = [];
    data.forEach((d, i) => {
      const cx = pad.l + gw * i + gw / 2;
      svg += `<rect class="bar-a" x="${cx - bw - 1}" y="${y(d.new_firms)}" width="${bw}" height="${Math.max(0, ih + pad.t - y(d.new_firms))}" rx="2"><title>Week of ${date(d.week)}: ${d.new_firms} new firms</title></rect>`;
      svg += `<rect class="bar-b" x="${cx + 1}" y="${y(d.new_users)}" width="${bw}" height="${Math.max(0, ih + pad.t - y(d.new_users))}" rx="2"><title>Week of ${date(d.week)}: ${d.new_users} new users</title></rect>`;
      pts.push([cx, y(d.active_users), d]);
      if (i % 2 === 0 || data.length <= 8) {
        const dt = new Date(`${d.week}T00:00:00`);
        svg += `<text x="${cx}" y="${H - 8}" text-anchor="middle">${dt.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}</text>`;
      }
    });
    svg += `<polyline class="line" points="${pts.map((p) => `${p[0]},${p[1]}`).join(' ')}"/>`;
    pts.forEach(([cx, cy, d]) => { svg += `<circle class="dot" cx="${cx}" cy="${cy}" r="3.2"><title>Week of ${date(d.week)}: ${d.active_users} active users</title></circle>`; });
    el.innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="New firms, new users and weekly active users over the last 12 weeks">${svg}</svg>`;
  }

  // ---- Firms
  const firmsUi = { q: '', status: 'all', sort: { key: 'name', dir: 'asc' } };
  async function pageFirms(params) {
    setNav('firms');
    setCrumbs([{ label: 'Firms' }]);
    if (params.get('sort') === 'seats') firmsUi.sort = { key: 'seat_use', dir: 'desc' };
    if (params.get('sort') === 'quiet') firmsUi.sort = { key: 'last_activity_at', dir: 'asc' };
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Firms</h1><p>Every firm on this deployment. Open a firm to see its people, usage and settings.</p></div>
        <div class="page-actions"><button type="button" class="btn" id="f-export">${ICON.download}Export CSV</button></div>
      </div>
      <section class="card">
        <div class="toolbar">
          <input type="search" class="field search-field" id="f-q" placeholder="Search firms" value="${h(firmsUi.q)}" aria-label="Search firms">
          <div class="chips" id="f-chips"></div>
        </div>
        <div id="f-table"><div class="skel" style="height:200px;margin:16px"></div></div>
      </section>`;
    if (params.get('status') === 'trial') firmsUi.status = 'trial';
    const [firmRows, planRows] = await Promise.all([api('/platform/firms'), api('/platform/plans')]);
    const planName = Object.fromEntries(planRows.map((p) => [p.key, p.name]));
    state.firms = firmRows.map((f) => ({
      ...f, seat_use: f.seat_limit ? f.members / f.seat_limit : 0, plan_name: planName[f.plan] || `${f.plan} (custom)`,
    }));
    const render = () => {
      const q = firmsUi.q.toLowerCase();
      const base = state.firms.filter((f) => !q || f.name.toLowerCase().includes(q) || f.slug.includes(q));
      const counts = { all: base.length, active: base.filter((f) => f.is_active).length, trial: base.filter((f) => f.trial_ends_at).length, off: base.filter((f) => !f.is_active).length };
      $('#f-chips').innerHTML = [['all', 'All'], ['active', 'Active'], ['trial', 'On trial'], ['off', 'Deactivated']].map(([k, l]) =>
        `<button type="button" class="chip ${firmsUi.status === k ? 'on' : ''}" data-chip="${k}">${l} <span class="n">${counts[k]}</span></button>`).join('');
      $$('[data-chip]').forEach((b) => b.addEventListener('click', () => { firmsUi.status = b.dataset.chip; render(); }));
      const keep = { all: () => true, active: (f) => f.is_active, trial: (f) => !!f.trial_ends_at, off: (f) => !f.is_active }[firmsUi.status] || (() => true);
      const list = sortBy(base.filter(keep), firmsUi.sort.key, firmsUi.sort.dir);
      state.firmsView = list;
      const root = $('#f-table');
      root.innerHTML = list.length ? `<div class="table-wrap"><table class="data">
        <thead><tr>${th('Firm', 'name', firmsUi.sort)}${th('Plan', 'plan', firmsUi.sort)}${th('Seats', 'seat_use', firmsUi.sort)}${th('Users', 'members', firmsUi.sort, 'r')}${th('Clients', 'clients', firmsUi.sort, 'r')}${th('Open tasks', 'open_tasks', firmsUi.sort, 'r')}${th('Last active', 'last_activity_at', firmsUi.sort)}${th('Created', 'created_at', firmsUi.sort)}<th>Status</th></tr></thead>
        <tbody>${list.map((f) => {
          const pct = f.seat_limit ? Math.min(100, Math.round((f.members / f.seat_limit) * 100)) : 0;
          return `<tr class="click" data-id="${f.id}">
            <td><div class="who">${avatar(f.name, 'sq')}<div><div class="nm">${h(f.name)}</div><div class="em">${h(f.slug)}</div></div></div></td>
            <td><div style="display:flex;gap:6px;flex-wrap:wrap"><span class="pill plain">${h(f.plan_name)}</span>${trialPill(f.trial_ends_at)}</div></td>
            <td>${f.seat_limit ? `<div class="meter"><div class="meter-bar"><span class="${pct >= 100 ? 'bad' : pct >= 90 ? 'warn' : ''}" style="width:${pct}%"></span></div><span class="num dim">${f.members}/${f.seat_limit}</span></div>` : '<span class="dim">Unlimited</span>'}</td>
            <td class="r num">${num(f.members)}</td><td class="r num">${num(f.clients)}</td><td class="r num">${num(f.open_tasks)}</td>
            <td class="num">${f.last_activity_at ? when(f.last_activity_at) : '<span class="dim">Never</span>'}</td>
            <td class="num">${date(f.created_at)}</td>
            <td>${f.is_active ? '<span class="pill ok">Active</span>' : '<span class="pill">Deactivated</span>'}</td>
          </tr>`;
        }).join('')}</tbody></table></div>
        <div class="table-foot"><span>${num(list.length)} firm${list.length === 1 ? '' : 's'}</span></div>`
        : '<div class="empty"><div class="t">No firms match</div>Try another search.</div>';
      bindSort(root, firmsUi.sort, render);
      $$('tbody tr', root).forEach((tr) => tr.addEventListener('click', () => { location.hash = `#/firms/${tr.dataset.id}`; }));
    };
    render();
    let t;
    $('#f-q').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { firmsUi.q = e.target.value.trim(); render(); }, 150); });
    $('#f-export').addEventListener('click', () => downloadCsv(`firms-${new Date().toISOString().slice(0, 10)}.csv`,
      ['Firm', 'Slug', 'Plan', 'Seat limit', 'Users', 'Clients', 'Open tasks', 'Last active', 'Created', 'Status'],
      (state.firmsView || []).map((f) => [f.name, f.slug, f.plan, f.seat_limit || 'Unlimited', f.members, f.clients, f.open_tasks, f.last_activity_at || '', f.created_at || '', f.is_active ? 'Active' : 'Deactivated'])));
  }

  // ---- Firm detail
  async function pageFirm(id, tab) {
    setNav('firms');
    skeleton();
    const [d, planList] = await Promise.all([api(`/platform/firms/${id}`), api('/platform/plans')]);
    const planLabel = (planList.find((p) => p.key === d.firm.plan) || { name: `${d.firm.plan} (custom)` }).name;
    const f = d.firm;
    setCrumbs([{ label: 'Firms', href: '#/firms' }, { label: f.name }]);
    tab = tab || 'overview';
    const pct = f.seat_limit ? Math.min(100, Math.round((f.members / f.seat_limit) * 100)) : 0;
    content().innerHTML = `
      <div class="hero">
        ${avatar(f.name, 'lg')}
        <div><h1>${h(f.name)}</h1>
          <div class="meta">${f.is_active ? '<span class="pill ok">Active</span>' : '<span class="pill">Deactivated</span>'}
            <span class="pill plain">${h(planLabel)} plan</span>${trialPill(f.trial_ends_at)}<span>Customer since ${date(f.created_at)}</span>
            ${f.last_activity_at ? `<span>Last active ${when(f.last_activity_at)}</span>` : ''}</div></div>
        <div class="page-actions">
          <a class="btn" href="#/users?firm=${f.id}&firm_name=${encodeURIComponent(f.name)}">View users</a>
          <a class="btn" href="#/support?view=all&firm=${f.id}&firm_name=${encodeURIComponent(f.name)}">Tickets</a>
          <button type="button" class="btn ${f.is_active ? 'btn-danger' : 'btn-primary'}" id="fd-toggle">${f.is_active ? 'Deactivate firm' : 'Reactivate firm'}</button>
        </div>
      </div>
      <div class="tabs" role="tablist">${[['overview', 'Overview'], ['members', `Members (${f.members})`], ['activity', 'Activity'], ['notes', 'Notes'], ['settings', 'Plan and seats']].map(([k, l]) =>
        `<button type="button" role="tab" class="tab ${tab === k ? 'on' : ''}" aria-selected="${tab === k}" data-tab="${k}">${l}</button>`).join('')}</div>
      <div id="fd-tab"></div>`;
    $$('[data-tab]').forEach((b) => b.addEventListener('click', () => { location.hash = `#/firms/${f.id}/${b.dataset.tab}`; }));
    $('#fd-toggle').addEventListener('click', async () => {
      const off = f.is_active;
      const ok = await confirmBox(off ? `Deactivate ${f.name}?` : `Reactivate ${f.name}?`,
        off ? `All ${f.members} users are signed out and cannot sign in until you reactivate the firm. Nothing is deleted.` : 'Its users can sign in again.',
        off ? 'Deactivate firm' : 'Reactivate firm', off);
      if (!ok) return;
      try { await api(`/platform/firms/${f.id}`, { method: 'PATCH', json: { is_active: !off } }); toast(off ? 'Firm deactivated.' : 'Firm reactivated.'); route(); } catch (err) { toast(err.message, 'error'); }
    });
    const body = $('#fd-tab');
    if (tab === 'overview') {
      const u = d.usage_30d;
      body.innerHTML = `
        <div class="grid two">
          <section class="card"><div class="card-head"><h2>Usage, last 30 days</h2></div><div class="card-body">
            <div class="stat-grid">
              <div class="stat"><div class="l">Sign-ins</div><div class="v">${num(u.sign_ins)}</div></div>
              <div class="stat"><div class="l">Filings prepared</div><div class="v">${num(u.filings_prepared)}</div></div>
              <div class="stat"><div class="l">Tasks completed</div><div class="v">${num(u.tasks_done)}</div></div>
              <div class="stat"><div class="l">Notices added</div><div class="v">${num(u.notices)}</div></div>
              <div class="stat"><div class="l">Research questions</div><div class="v">${num(u.research_questions)}</div></div>
              <div class="stat"><div class="l">Reconciliations</div><div class="v">${num(u.reconciliations)}</div></div>
            </div></div></section>
          <section class="card"><div class="card-head"><h2>Account</h2></div><div class="card-body">
            <dl class="props">
              <dt>Owners</dt><dd>${d.owners.length ? d.owners.map((o) => `${h(o.name)} <span class="dim">${h(o.email)}</span>`).join('<br>') : '<span class="dim">None active</span>'}</dd>
              <dt>Firm GSTIN</dt><dd>${d.gstin ? h(d.gstin) : '<span class="dim">Not given</span>'}</dd>
              <dt>Seats</dt><dd>${f.seat_limit ? `<div class="meter"><div class="meter-bar"><span class="${pct >= 100 ? 'bad' : pct >= 90 ? 'warn' : ''}" style="width:${pct}%"></span></div><span class="num">${f.members} of ${f.seat_limit}</span></div>` : `${f.members} used, no limit`}</dd>
              <dt>Clients</dt><dd class="num">${num(f.clients)}</dd>
              <dt>Open tasks</dt><dd class="num">${num(f.open_tasks)}</dd>
              <dt>Workspace ID</dt><dd class="dim">${h(f.slug)}</dd>
            </dl></div></section>
        </div>`;
    } else if (tab === 'members') {
      body.innerHTML = '<section class="card" id="fd-members"><div class="skel" style="height:160px;margin:16px"></div></section>';
      const ui = { sort: { key: 'full_name', dir: 'asc' }, page: 1, perPage: 50, selected: new Set() };
      const reload = async () => { ui.users = await loadUsers({ firm_id: f.id }); };
      await reload();
      const draw = () => usersTable($('#fd-members'), ui.users, {
        ...ui, set page(v) { ui.page = v; }, get page() { return ui.page; },
        selectable: false, showFirm: false, rerender: draw,
        onOpen: (u) => openUser(u, async () => { await reload(); draw(); }),
      });
      draw();
    } else if (tab === 'activity') {
      body.innerHTML = `<section class="card"><div class="card-head"><div><h2>People and settings activity</h2><div class="sub">Sign-ins, members, settings and admin changes. Client work is not shown.</div></div></div>
        <div class="card-body">${d.activity.length ? `<ul class="timeline">${d.activity.map((e) => `
          <li><span class="dot ${e.kind.startsWith('platform') ? 'platform' : 'user'}"></span><div>${h(e.summary)}</div><span class="when" title="${h(e.at)}">${when(e.at)}</span></li>`).join('')}</ul>` : '<div class="dim">No activity yet.</div>'}</div></section>`;
    } else if (tab === 'notes') {
      const draw = async () => {
        const notes = await api(`/platform/firms/${f.id}/notes`);
        $('#fd-notes').innerHTML = notes.length ? `<ul class="notes">${notes.map((n) => `
          <li class="note ${n.pinned ? 'pinned' : ''}">
            <div class="note-head">${avatar(n.author_name)}<span class="nm">${h(n.author_name)}</span><span class="dim" title="${h(n.created_at || '')}">${when(n.created_at)}</span>
              ${n.pinned ? '<span class="tag">Pinned</span>' : ''}
              <span style="margin-left:auto;display:flex;gap:4px">
                <button type="button" class="btn btn-sm btn-ghost" data-pin="${n.id}" data-on="${n.pinned ? 1 : 0}">${n.pinned ? 'Unpin' : 'Pin'}</button>
                <button type="button" class="btn btn-sm btn-ghost btn-danger" data-del-note="${n.id}">Delete</button></span></div>
            <div class="note-body">${h(n.body)}</div></li>`).join('')}</ul>`
          : '<div class="dim" style="padding:4px 0">No notes yet. Keep renewal dates, calls and requests here.</div>';
        $$('[data-pin]').forEach((b) => b.addEventListener('click', async () => {
          try { await api(`/platform/firms/${f.id}/notes/${b.dataset.pin}`, { method: 'PATCH', json: { pinned: b.dataset.on !== '1' } }); await draw(); } catch (err) { toast(err.message, 'error'); }
        }));
        $$('[data-del-note]').forEach((b) => b.addEventListener('click', async () => {
          if (!(await confirmBox('Delete note?', 'The note is removed for good.', 'Delete', true))) return;
          try { await api(`/platform/firms/${f.id}/notes/${b.dataset.delNote}`, { method: 'DELETE' }); toast('Note deleted.'); await draw(); } catch (err) { toast(err.message, 'error'); }
        }));
      };
      body.innerHTML = `<section class="card" style="max-width:820px"><div class="card-head"><div><h2>Notes</h2><div class="sub">Private to platform admins. ${h(f.name)} never sees these, and they are not in its data export.</div></div></div>
        <div class="card-body">
          <form id="fd-note-form" class="composer note" style="border:0;padding:0 0 16px">
            <textarea id="fd-note" required maxlength="4000" placeholder="For example: called the owner about renewal; wants GSTR-9 support"></textarea>
            <div class="composer-foot"><label class="hint" style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="fd-note-pin"> Pin to the top</label>
              <button type="submit" class="btn btn-primary">Add note</button></div>
          </form>
          <div id="fd-notes"><div class="skel" style="height:80px"></div></div></div></section>`;
      $('#fd-note-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        try {
          await api(`/platform/firms/${f.id}/notes`, { method: 'POST', json: { body: $('#fd-note').value, pinned: $('#fd-note-pin').checked } });
          $('#fd-note').value = '';
          $('#fd-note-pin').checked = false;
          toast('Note added.');
          await draw();
        } catch (err) { toast(err.message, 'error'); }
      });
      await draw();
    } else {
      const plans = await api('/platform/plans');
      const known = plans.some((p) => p.key === f.plan);
      body.innerHTML = `<section class="card" style="max-width:680px"><div class="card-head"><h2>Plan and seats</h2></div>
        <div class="card-body"><form id="fd-form" style="display:grid;gap:14px">
          <label class="field-row"><span>Plan</span><select class="field" id="fd-plan">
            ${plans.map((p) => `<option value="${h(p.key)}" ${p.key === f.plan ? 'selected' : ''}>${h(p.name)} - ${p.seat_limit ? `${p.seat_limit} seats` : 'unlimited seats'}, ${h(rupees(p.price_month))}</option>`).join('')}
            ${known ? '' : `<option value="${h(f.plan)}" selected>${h(f.plan)} (custom, not in the catalog)</option>`}
          </select></label>
          <label class="field-row"><span>Seat limit (0 = unlimited)</span><input class="field num" type="number" min="0" max="100000" id="fd-seats" value="${f.seat_limit}" required style="width:160px"></label>
          <div class="dim" style="font-size:12.5px">Picking a plan fills in its seats; you can still set a different limit for this firm. The firm uses ${f.members} seat${f.members === 1 ? '' : 's'}. A lower limit stops new members being added; nobody is removed.</div>
          <div><button type="submit" class="btn btn-primary">Save plan and seats</button></div>
        </form></div></section>
        <section class="card" style="max-width:680px;margin-top:16px"><div class="card-head"><div><h2>Free trial</h2><div class="sub">${f.trial_ends_at ? `${trialPill(f.trial_ends_at)} <span class="dim">until ${date(f.trial_ends_at)}</span>` : 'Not on a trial. Set an end date to start one.'}</div></div></div>
        <div class="card-body"><form id="fd-trial-form" style="display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap">
          <label class="field-row"><span>Trial ends on</span><input class="field" type="date" id="fd-trial" value="${h(f.trial_ends_at || '')}" required style="width:180px"></label>
          <button type="button" class="btn" data-extend="7">+7 days</button><button type="button" class="btn" data-extend="30">+30 days</button>
          <button type="submit" class="btn btn-primary">${f.trial_ends_at ? 'Save date' : 'Start trial'}</button>
          ${f.trial_ends_at ? '<button type="button" class="btn" id="fd-trial-end">End trial, keep plan</button>' : ''}
        </form><p class="dim" style="font-size:12.5px;margin:12px 0 0">The firm's owners and admins see the trial in their workspace, with a reminder in the last week. Nothing is switched off when it ends; you decide what to do from here.</p></div></section>`;
      $('#fd-plan').addEventListener('change', () => {
        const p = plans.find((x) => x.key === $('#fd-plan').value);
        if (p) $('#fd-seats').value = p.seat_limit;
      });
      $('#fd-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        try {
          await api(`/platform/firms/${f.id}`, { method: 'PATCH', json: { plan: $('#fd-plan').value, seat_limit: Number($('#fd-seats').value) } });
          toast('Saved.');
          route();
        } catch (err) { toast(err.message, 'error'); }
      });
      $$('[data-extend]').forEach((b) => b.addEventListener('click', () => {
        const base = $('#fd-trial').value ? new Date(`${$('#fd-trial').value}T00:00:00`) : new Date();
        const today = new Date(new Date().toDateString());
        const from = base < today ? today : base;
        from.setDate(from.getDate() + Number(b.dataset.extend));
        $('#fd-trial').value = `${from.getFullYear()}-${String(from.getMonth() + 1).padStart(2, '0')}-${String(from.getDate()).padStart(2, '0')}`;
      }));
      const saveTrial = async (value, msg) => {
        try { await api(`/platform/firms/${f.id}`, { method: 'PATCH', json: { trial_ends_at: value } }); toast(msg); route(); } catch (err) { toast(err.message, 'error'); }
      };
      $('#fd-trial-form').addEventListener('submit', (e) => { e.preventDefault(); saveTrial($('#fd-trial').value, 'Trial saved.'); });
      if ($('#fd-trial-end')) $('#fd-trial-end').addEventListener('click', async () => {
        if (!(await confirmBox('End trial?', `${h(f.name)} stays on its plan and the trial reminder goes away.`, 'End trial'))) return;
        saveTrial(null, 'Trial ended.');
      });
    }
  }

  // ---- Users
  const usersUi = { q: '', status: 'all', firm: null, sort: { key: 'created_at', dir: 'desc' }, page: 1, perPage: 50, selected: new Set() };
  const USER_FILTERS = [
    ['all', 'All', () => true],
    ['active', 'Active', (u) => userStatus(u).key === 'active'],
    ['never', 'Invited, not signed in', (u) => u.is_active && !u.last_login_at],
    ['locked', 'Locked out', (u) => u.is_active && u.locked],
    ['no2fa', 'No two-factor', (u) => u.is_active && !u.totp_enabled],
    ['unverified', 'Email not confirmed', (u) => u.is_active && u.email_verified === false],
    ['deactivated', 'Deactivated', (u) => !u.is_active],
  ];
  async function pageUsers(params) {
    setNav('users');
    setCrumbs([{ label: 'Users' }]);
    if (params.has('q')) usersUi.q = params.get('q');
    if (params.has('status')) usersUi.status = params.get('status');
    if (params.has('firm')) usersUi.firm = { id: Number(params.get('firm')), name: params.get('firm_name') || 'Firm' };
    usersUi.selected.clear();
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Users</h1><p>Everyone in every firm. Open a user to reset their password, unlock them, sign them out or change their access.</p></div>
        <div class="page-actions"><button type="button" class="btn" id="u-export">${ICON.download}Export CSV</button></div>
      </div>
      <section class="card">
        <div class="toolbar">
          <input type="search" class="field search-field" id="u-q" placeholder="Search name, email or firm" value="${h(usersUi.q)}" aria-label="Search users">
          <span id="u-firm"></span>
          <div class="chips" id="u-chips"></div>
        </div>
        <div id="u-bulk"></div>
        <div id="u-table"><div class="skel" style="height:240px;margin:16px"></div></div>
      </section>`;
    const reload = async () => {
      state.users = await loadUsers(usersUi.firm ? { firm_id: usersUi.firm.id } : {});
    };
    const render = () => {
      const q = usersUi.q.toLowerCase();
      const base = state.users.filter((u) => !q || u.full_name.toLowerCase().includes(q) || u.email.includes(q) || u.firm_name.toLowerCase().includes(q));
      $('#u-chips').innerHTML = USER_FILTERS.map(([k, l, fn]) =>
        `<button type="button" class="chip ${usersUi.status === k ? 'on' : ''}" data-chip="${k}">${l} <span class="n">${base.filter(fn).length}</span></button>`).join('');
      $$('#u-chips [data-chip]').forEach((b) => b.addEventListener('click', () => { usersUi.status = b.dataset.chip; usersUi.page = 1; render(); }));
      $('#u-firm').innerHTML = usersUi.firm ? `<span class="filter-tag">Firm: ${h(usersUi.firm.name)}<button type="button" id="u-firm-x" aria-label="Show all firms">${ICON.x}</button></span>` : '';
      if (usersUi.firm) $('#u-firm-x').addEventListener('click', async () => { usersUi.firm = null; history.replaceState(null, '', '#/users'); await reload(); render(); });
      const fn = (USER_FILTERS.find((x) => x[0] === usersUi.status) || USER_FILTERS[0])[2];
      const list = base.filter(fn);
      state.usersView = list;
      [...usersUi.selected].forEach((id) => { if (!list.some((u) => u.id === id)) usersUi.selected.delete(id); });
      const n = usersUi.selected.size;
      $('#u-bulk').innerHTML = n ? `<div class="bulk"><span>${n} selected</span>
        <button type="button" class="btn btn-sm" data-bulk="sign-out">Sign out</button>
        <button type="button" class="btn btn-sm" data-bulk="reactivate">Reactivate</button>
        <button type="button" class="btn btn-sm btn-danger" data-bulk="deactivate">Deactivate</button>
        <span class="spacer" style="flex:1"></span><button type="button" class="btn btn-sm btn-ghost" id="u-clear">Clear selection</button></div>` : '';
      if (n) {
        $('#u-clear').addEventListener('click', () => { usersUi.selected.clear(); render(); });
        $$('[data-bulk]').forEach((b) => b.addEventListener('click', () => bulk(b.dataset.bulk)));
      }
      usersTable($('#u-table'), list, {
        sort: usersUi.sort, selected: usersUi.selected, perPage: usersUi.perPage,
        get page() { return usersUi.page; }, set page(v) { usersUi.page = v; },
        selectable: true, showFirm: true, rerender: render,
        onOpen: (u) => openUser(u, async () => { await reload(); render(); }),
      });
    };
    const bulk = async (act) => {
      const ids = [...usersUi.selected].filter((id) => !state.me || id !== state.me.user.id);
      const label = { 'sign-out': 'Sign out', deactivate: 'Deactivate', reactivate: 'Reactivate' }[act];
      const ok = await confirmBox(`${label} ${ids.length} user${ids.length === 1 ? '' : 's'}?`,
        act === 'deactivate' ? 'They are signed out and cannot sign in. A firm\'s only owner is skipped.' : 'Each change is recorded in the firm\'s activity trail.',
        label, act === 'deactivate');
      if (!ok) return;
      let done = 0;
      const failed = [];
      for (const id of ids) {
        try {
          if (act === 'sign-out') await api(`/platform/users/${id}/sign-out`, { method: 'POST' });
          else await api(`/platform/users/${id}`, { method: 'PATCH', json: { is_active: act === 'reactivate' } });
          done += 1;
        } catch (err) {
          const u = state.users.find((x) => x.id === id);
          failed.push(`${u ? u.full_name : id}: ${err.message}`);
        }
      }
      usersUi.selected.clear();
      await reload();
      render();
      toast(`${label}: ${done} done${failed.length ? `, ${failed.length} skipped` : ''}.`, failed.length ? 'error' : undefined);
      if (failed.length) confirmBox('Some users were skipped', `<ul style="margin:0;padding-left:18px">${failed.map((x) => `<li>${h(x)}</li>`).join('')}</ul>`, 'OK');
    };
    await reload();
    render();
    let t;
    $('#u-q').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { usersUi.q = e.target.value.trim(); usersUi.page = 1; render(); }, 150); });
    $('#u-export').addEventListener('click', () => downloadCsv(`users-${new Date().toISOString().slice(0, 10)}.csv`,
      ['Name', 'Email', 'Firm', 'Role', 'Status', 'Two-factor', 'Google / Microsoft', 'Last sign-in', 'Joined'],
      (state.usersView || []).map((u) => [u.full_name, u.email, u.firm_name, ROLE[u.role], userStatus(u).key, u.totp_enabled ? 'Yes' : 'No', u.sign_in_with.join(' '), u.last_login_at || '', u.created_at || ''])));
  }

  // ---- Support
  const T_STATUS = { open: 'Open', in_progress: 'In progress', waiting: 'Waiting on customer', resolved: 'Resolved', closed: 'Closed' };
  const T_PILL = { open: 'info', in_progress: 'info', waiting: 'warn', resolved: 'ok', closed: 'plain' };
  const T_CAT = { question: 'How do I', bug: 'Not working', filing: 'Returns and filing', account: 'Sign-in and account', billing: 'Plan and billing', feature: 'Feature request' };
  const T_PRIO = { low: 'Low', normal: 'Normal', high: 'High', urgent: 'Urgent' };
  const T_VIEWS = [
    ['open', 'All open'], ['unassigned', 'Unassigned'], ['mine', 'Assigned to me'], ['urgent', 'High and urgent'],
    ['overdue', 'Over 24 h'], ['waiting', 'Waiting on customer'], ['resolved', 'Resolved'], ['all', 'All'],
  ];
  const ticketsUi = { view: 'open', q: '', firm: null, sort: { key: 'updated_at', dir: 'desc' } };
  const statusPill = (st) => `<span class="pill ${T_PILL[st] || 'plain'}">${T_STATUS[st] || h(st)}</span>`;
  const prio = (p) => `<span class="prio ${p}">${T_PRIO[p] || h(p)}</span>`;
  const isLate = (t) => (t.status === 'open' || t.status === 'in_progress') && t.last_customer_at
    && (Date.now() - new Date(t.last_customer_at).getTime()) > 24 * 3600 * 1000;

  async function refreshSupportCount() {
    try {
      const c = await api('/platform/tickets/counts');
      const n = c.open - c.waiting;
      const el = $('#nav-support-count');
      el.textContent = n;
      el.hidden = n <= 0;
      return c;
    } catch (_) { return null; }
  }

  async function pageSupport(params) {
    setNav('support');
    setCrumbs([{ label: 'Support' }]);
    if (params.has('view')) ticketsUi.view = params.get('view');
    if (params.has('firm')) ticketsUi.firm = { id: Number(params.get('firm')), name: params.get('firm_name') || 'Firm' };
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Support</h1><p>Tickets raised by firms from their workspace. Reply, add internal notes, assign and resolve. The requester is emailed when you reply.</p></div>
        <div class="page-actions"><button type="button" class="btn" id="t-export">${ICON.download}Export CSV</button></div>
      </div>
      <div class="grid kpis" id="t-kpis">${'<div class="card kpi"><div class="skel" style="height:52px"></div></div>'.repeat(4)}</div>
      <section class="card">
        <div class="toolbar">
          <input type="search" class="field search-field" id="t-q" placeholder="Search subject, firm or #number" value="${h(ticketsUi.q)}" aria-label="Search tickets">
          <span id="t-firm"></span>
          <div class="chips" id="t-chips"></div>
        </div>
        <div id="t-table"><div class="skel" style="height:220px;margin:16px"></div></div>
      </section>`;
    let rows = [];
    let seq = 0;
    const counts = await refreshSupportCount();
    if (counts) {
      $('#t-kpis').innerHTML = `
        <div class="card kpi"><div class="kpi-label">Waiting on you</div><div class="kpi-value">${num(counts.open - counts.waiting)}</div><div class="kpi-foot">${num(counts.unassigned)} unassigned</div></div>
        <div class="card kpi"><div class="kpi-label">Over 24 hours</div><div class="kpi-value" style="${counts.overdue ? 'color:var(--bad)' : ''}">${num(counts.overdue)}</div><div class="kpi-foot">without an answer</div></div>
        <div class="card kpi"><div class="kpi-label">High and urgent</div><div class="kpi-value">${num(counts.urgent)}</div><div class="kpi-foot">open</div></div>
        <div class="card kpi"><div class="kpi-label">Resolved, 7 days</div><div class="kpi-value">${num(counts.resolved_7d)}</div><div class="kpi-foot">${num(counts.waiting)} waiting on customers</div></div>`;
    }
    const load = async () => {
      const mine = ++seq;
      const p = new URLSearchParams({ view: ticketsUi.view });
      if (ticketsUi.q) p.set('q', ticketsUi.q);
      if (ticketsUi.firm) p.set('firm_id', ticketsUi.firm.id);
      const data = await api(`/platform/tickets?${p}`);
      if (mine !== seq) return; // a newer search has started
      rows = data.map((x) => ({ ...x, prio_rank: { urgent: 0, high: 1, normal: 2, low: 3 }[x.priority] }));
      draw();
    };
    const draw = () => {
      $('#t-chips').innerHTML = T_VIEWS.map(([k, l]) => `<button type="button" class="chip ${ticketsUi.view === k ? 'on' : ''}" data-chip="${k}">${l}</button>`).join('');
      $$('#t-chips [data-chip]').forEach((b) => b.addEventListener('click', () => { ticketsUi.view = b.dataset.chip; load(); }));
      $('#t-firm').innerHTML = ticketsUi.firm ? `<span class="filter-tag">Firm: ${h(ticketsUi.firm.name)}<button type="button" id="t-firm-x" aria-label="Show all firms">${ICON.x}</button></span>` : '';
      if (ticketsUi.firm) $('#t-firm-x').addEventListener('click', () => { ticketsUi.firm = null; history.replaceState(null, '', '#/support'); load(); });
      const list = sortBy(rows, ticketsUi.sort.key, ticketsUi.sort.dir);
      const root = $('#t-table');
      root.innerHTML = list.length ? `<div class="table-wrap"><table class="data">
        <thead><tr>${th('Ticket', 'subject', ticketsUi.sort)}${th('Firm', 'firm_name', ticketsUi.sort)}${th('Priority', 'prio_rank', ticketsUi.sort)}${th('Assignee', 'assignee_name', ticketsUi.sort)}${th('Customer last wrote', 'last_customer_at', ticketsUi.sort)}${th('Updated', 'updated_at', ticketsUi.sort)}<th>Status</th></tr></thead>
        <tbody>${list.map((t) => `<tr class="click" data-id="${t.id}">
          <td><div class="nm" style="font-weight:600">${h(t.subject)}</div><div class="dim" style="font-size:12.5px">#${t.id} · ${h(T_CAT[t.category] || t.category)} · ${h(t.requester_name)}</div></td>
          <td><a class="link" href="#/firms/${t.firm_id}" data-stop>${h(t.firm_name)}</a></td>
          <td>${prio(t.priority)}</td>
          <td>${t.assignee_name ? `<div class="who">${avatar(t.assignee_name)}<span>${h(t.assignee_name)}</span></div>` : '<span class="dim">Unassigned</span>'}</td>
          <td class="num"><span class="age ${isLate(t) ? 'late' : ''}">${when(t.last_customer_at)}</span></td>
          <td class="num">${when(t.updated_at)}</td>
          <td>${statusPill(t.status)}</td></tr>`).join('')}</tbody></table></div>
        <div class="table-foot"><span>${num(list.length)} ticket${list.length === 1 ? '' : 's'}</span></div>`
        : `<div class="empty"><div class="t">${ticketsUi.view === 'open' ? 'Inbox zero' : 'No tickets here'}</div>${ticketsUi.view === 'open' ? 'No firm is waiting on support.' : 'Try another view or search.'}</div>`;
      bindSort(root, ticketsUi.sort, draw);
      $$('tbody tr', root).forEach((tr) => tr.addEventListener('click', (e) => {
        if (e.target.closest('[data-stop]')) return;
        location.hash = `#/support/${tr.dataset.id}`;
      }));
    };
    await load();
    let t;
    $('#t-q').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { ticketsUi.q = e.target.value.trim(); load(); }, 200); });
    $('#t-export').addEventListener('click', () => downloadCsv(`tickets-${new Date().toISOString().slice(0, 10)}.csv`,
      ['Number', 'Subject', 'Firm', 'Requester', 'Topic', 'Priority', 'Status', 'Assignee', 'Created', 'First response', 'Updated'],
      rows.map((x) => [x.id, x.subject, x.firm_name, x.requester_name, T_CAT[x.category] || x.category, x.priority, T_STATUS[x.status], x.assignee_name || '', x.created_at, x.first_response_at || '', x.updated_at])));
  }

  async function pageTicket(id) {
    setNav('support');
    skeleton();
    const [t, admins] = await Promise.all([api(`/platform/tickets/${id}`), api('/platform/tickets/admins')]);
    setCrumbs([{ label: 'Support', href: '#/support' }, { label: `#${t.id}` }]);
    const opt = (o, sel) => Object.entries(o).map(([k, v]) => `<option value="${k}" ${k === sel ? 'selected' : ''}>${v}</option>`).join('');
    const mode = { note: false };
    content().innerHTML = `
      <div class="page-head">
        <div><h1 style="font-size:22px">${h(t.subject)}</h1>
          <p style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px">${statusPill(t.status)} ${prio(t.priority)}
            <span class="dim">#${t.id} · opened ${when(t.created_at)} by ${h(t.requester_name)}, <a class="link" href="#/firms/${t.firm_id}">${h(t.firm_name)}</a></span></p></div>
        <div class="page-actions">
          ${t.status === 'resolved' || t.status === 'closed'
            ? '<button type="button" class="btn" data-set-status="open">Reopen</button>'
            : '<button type="button" class="btn btn-primary" data-set-status="resolved">Mark resolved</button>'}
        </div>
      </div>
      <div class="ticket-layout">
        <section class="card">
          <ol class="thread">${t.thread.map((m) => `
            <li class="msg ${m.internal ? 'note' : m.from_platform ? 'staff' : ''}">
              ${avatar(m.author_name)}
              <div><div class="msg-head"><span class="nm">${h(m.author_name)}</span>
                ${m.internal ? '<span class="tag">Internal note</span>' : m.from_platform ? '<span class="tag">Support</span>' : `<span class="tag">${h(t.firm_name)}</span>`}
                <span class="t" title="${h(m.created_at || '')}">${when(m.created_at)}</span></div>
                <div class="msg-body">${h(m.body)}</div>
                ${(m.attachments || []).length ? `<div class="file-chips">${m.attachments.map((f) => `
                  <button type="button" class="file-chip" data-file="/platform/tickets/${t.id}/attachments/${f.id}" data-name="${h(f.filename)}">
                    <span class="file-ext">${h((f.filename.split('.').pop() || 'file').slice(0, 4).toUpperCase())}</span>
                    <span class="file-name">${h(f.filename)}</span><span class="file-size">${f.size < 1048576 ? `${Math.max(1, Math.round(f.size / 1024))} KB` : `${(f.size / 1048576).toFixed(1)} MB`}</span>
                  </button>`).join('')}</div>` : ''}</div>
            </li>`).join('')}</ol>
          <form class="composer" id="composer">
            <div class="composer-tabs" role="tablist">
              <button type="button" class="on" data-mode="reply" role="tab" aria-selected="true">Reply to customer</button>
              <button type="button" data-mode="note" role="tab" aria-selected="false">Internal note</button>
            </div>
            <textarea id="c-body" required maxlength="10000" placeholder="Write your reply. ${h(t.requester_name)} is emailed."></textarea>
            <div class="composer-foot">
              <span class="hint" id="c-hint">Sending sets the ticket to "Waiting on customer".</span>
              <select class="field" id="c-status" aria-label="Status after sending">
                <option value="">Then: waiting on customer</option>
                <option value="in_progress">Then: in progress</option>
                <option value="resolved">Then: resolved</option>
              </select>
              <label class="btn" for="c-file" id="c-attach" title="PDF, image, Excel or CSV up to 5 MB">Attach</label>
              <input type="file" id="c-file" hidden accept=".pdf,.png,.jpg,.jpeg,.xlsx,.csv,.txt,.json">
              <button type="submit" class="btn btn-primary" id="c-send">Send reply</button>
            </div>
          </form>
        </section>
        <div class="side-stack">
          <section class="card"><div class="card-head"><h2>Properties</h2></div><div class="card-body">
            <label class="field-row"><span>Status</span><select class="field" id="p-status">${opt(T_STATUS, t.status)}</select></label>
            <label class="field-row"><span>Priority</span><select class="field" id="p-priority">${opt(T_PRIO, t.priority)}</select></label>
            <label class="field-row"><span>Topic</span><select class="field" id="p-category">${opt(T_CAT, t.category)}</select></label>
            <label class="field-row"><span>Assignee</span><select class="field" id="p-assignee">
              <option value="">Unassigned</option>${admins.map((a) => `<option value="${a.id}" ${a.id === t.assignee_id ? 'selected' : ''}>${h(a.name)}${state.me && a.id === state.me.user.id ? ' (you)' : ''}</option>`).join('')}</select></label>
          </div></section>
          <section class="card"><div class="card-head"><h2>Requester</h2></div><div class="card-body">
            <div class="who" style="margin-bottom:12px">${avatar(t.requester_name)}<div><div class="nm">${h(t.requester_name)}</div><div class="em">${h(t.requester_email || '')}</div></div></div>
            <dl class="props">
              <dt>Firm</dt><dd><a class="link" href="#/firms/${t.firm_id}">${h(t.firm_name)}</a></dd>
              <dt>Opened</dt><dd>${date(t.created_at)}</dd>
              <dt>First reply</dt><dd>${t.first_response_at ? when(t.first_response_at) : '<span class="dim">Not yet</span>'}</dd>
            </dl>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
              ${t.requester_email ? `<a class="btn btn-sm" href="#/users?q=${encodeURIComponent(t.requester_email)}">Open user</a>` : ''}
              <a class="btn btn-sm" href="#/support?view=all&firm=${t.firm_id}&firm_name=${encodeURIComponent(t.firm_name)}">Firm's tickets</a>
            </div>
          </div></section>
        </div>
      </div>`;
    const change = async (json, msg) => {
      try { await api(`/platform/tickets/${t.id}`, { method: 'PATCH', json }); toast(msg); await route(); refreshSupportCount(); } catch (err) { toast(err.message, 'error'); }
    };
    $('#p-status').addEventListener('change', (e) => change({ status: e.target.value }, `Status: ${T_STATUS[e.target.value]}.`));
    $('#p-priority').addEventListener('change', (e) => change({ priority: e.target.value }, `Priority: ${T_PRIO[e.target.value]}.`));
    $('#p-category').addEventListener('change', (e) => change({ category: e.target.value }, 'Topic changed.'));
    $('#p-assignee').addEventListener('change', (e) => change(e.target.value ? { assignee_id: Number(e.target.value) } : { unassign: true }, e.target.value ? 'Assigned.' : 'Unassigned.'));
    $$('[data-set-status]').forEach((b) => b.addEventListener('click', () => change({ status: b.dataset.setStatus }, b.dataset.setStatus === 'resolved' ? 'Marked resolved.' : 'Reopened.')));
    $$('[data-file]').forEach((b) => b.addEventListener('click', async () => {
      try {
        const name = b.dataset.name;
        const res = await fetch(b.dataset.file, { credentials: 'same-origin' });
        if (!res.ok) throw new Error('Could not download the file.');
        const href = URL.createObjectURL(await res.blob());
        const a = Object.assign(document.createElement('a'), { href, download: name });
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(href), 2000);
      } catch (err) { toast(err.message, 'error'); }
    }));
    $('#c-file').addEventListener('change', async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append('file', file);
      try {
        await api(`/platform/tickets/${t.id}/attachments`, { method: 'POST', body: fd });
        toast(`Attached ${file.name}. ${t.requester_name} can see it.`);
        await route();
      } catch (err) { toast(err.message, 'error'); e.target.value = ''; }
    });
    const form = $('#composer');
    $$('[data-mode]', form).forEach((b) => b.addEventListener('click', () => {
      mode.note = b.dataset.mode === 'note';
      $$('[data-mode]', form).forEach((x) => { x.classList.toggle('on', x === b); x.classList.toggle('note', x === b && mode.note); x.setAttribute('aria-selected', String(x === b)); });
      form.classList.toggle('note', mode.note);
      $('#c-body').placeholder = mode.note ? 'Only platform admins see internal notes. The firm is not told.' : `Write your reply. ${t.requester_name} is emailed.`;
      $('#c-hint').textContent = mode.note ? 'Not shown to the firm, not emailed.' : 'Sending sets the ticket to "Waiting on customer".';
      $('#c-status').hidden = mode.note;
      $('#c-send').textContent = mode.note ? 'Add note' : 'Send reply';
      $('#c-body').focus();
    }));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = $('#c-send');
      btn.disabled = true;
      try {
        const json = { body: $('#c-body').value, internal: mode.note };
        if (!mode.note && $('#c-status').value) json.status = $('#c-status').value;
        await api(`/platform/tickets/${t.id}/messages`, { method: 'POST', json });
        toast(mode.note ? 'Note added.' : 'Reply sent.');
        await route();
        refreshSupportCount();
      } catch (err) { toast(err.message, 'error'); btn.disabled = false; }
    });
    $('#c-body').addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) form.requestSubmit(); });
  }

  // ---- Announcements
  const A_LEVEL = { info: 'News', warning: 'Important', maintenance: 'Maintenance' };
  const A_PILL = { scheduled: 'info', live: 'ok', ended: 'plain' };
  const localInput = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  };
  // ---- Plans and trials (ADR 0052)
  const rupees = (n) => (n === null || n === undefined ? 'On request' : n === 0 ? 'Free' : `\u20b9${num(n)} / month`);
  const daysLeft = (iso) => Math.round((new Date(`${iso}T00:00:00`) - new Date(new Date().toDateString())) / 86400000);
  function trialPill(iso) {
    if (!iso) return '';
    const d = daysLeft(iso);
    if (d < 0) return `<span class="pill bad" title="Trial ended ${h(iso)}">Trial ended</span>`;
    return `<span class="pill ${d <= 7 ? 'warn' : 'plain'}" title="Trial ends ${h(iso)}">Trial: ${d === 0 ? 'ends today' : `${d} day${d === 1 ? '' : 's'} left`}</span>`;
  }

  async function pagePlans() {
    setNav('plans');
    setCrumbs([{ label: 'Plans' }]);
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Plans</h1><p>What you sell: seats, a monthly price to show, and a free trial for new sign-ups. New firms start on the default plan. Prices are for display; no payments are taken here.</p></div>
        <div class="page-actions"><button type="button" class="btn btn-primary" id="pl-new">New plan</button></div>
      </div>
      <div class="plan-grid" id="pl-grid"><div class="skel" style="height:180px"></div></div>`;
    const plans = await api('/platform/plans');
    $('#pl-new').addEventListener('click', () => editPlan(null));
    $('#pl-grid').innerHTML = plans.map((p) => `
      <button type="button" class="plan-card ${p.is_default ? 'default' : ''}" data-plan="${p.id}">
        <div class="plan-top"><span class="plan-name">${h(p.name)}</span>${p.is_default ? '<span class="pill ok">Default for sign-ups</span>' : ''}</div>
        <div class="plan-price">${rupees(p.price_month)}</div>
        ${p.description ? `<div class="plan-desc">${h(p.description)}</div>` : ''}
        <ul class="plan-facts">
          <li>${p.seat_limit ? `${num(p.seat_limit)} seats` : 'Unlimited seats'}</li>
          <li>${p.trial_days ? `${p.trial_days}-day free trial` : 'No trial'}</li>
          <li><span class="dim">Key</span> <code>${h(p.key)}</code></li>
        </ul>
        <div class="plan-foot">${num(p.firms)} firm${p.firms === 1 ? '' : 's'} on this plan</div>
      </button>`).join('') || '<div class="empty"><div class="t">No plans yet</div>Add the plans you sell.</div>';
    $$('[data-plan]').forEach((b) => b.addEventListener('click', () => editPlan(plans.find((p) => p.id === Number(b.dataset.plan)))));
  }

  function editPlan(p) {
    openPanel('Plan', p ? p.name : 'New plan', `
      <form id="pl-form" style="display:grid;gap:14px">
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
          <label class="field-row"><span>Name</span><input class="field" id="pl-name" required maxlength="60" value="${h(p ? p.name : '')}" placeholder="Pro"></label>
          <label class="field-row"><span>Key</span><input class="field" id="pl-key" required maxlength="30" pattern="[a-z0-9][a-z0-9\-]*" value="${h(p ? p.key : '')}" ${p ? 'disabled' : ''} placeholder="pro"></label>
        </div>
        <label class="field-row"><span>Description (optional)</span><input class="field" id="pl-desc" maxlength="300" value="${h(p ? p.description : '')}" placeholder="For growing practices"></label>
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px">
          <label class="field-row"><span>Seats (0 = unlimited)</span><input class="field num" type="number" min="0" max="100000" id="pl-seats" required value="${p ? p.seat_limit : 10}"></label>
          <label class="field-row"><span>Price a month, \u20b9</span><input class="field num" type="number" min="0" id="pl-price" value="${p && p.price_month !== null ? p.price_month : ''}" placeholder="On request"></label>
          <label class="field-row"><span>Trial days</span><input class="field num" type="number" min="0" max="365" id="pl-trial" value="${p ? p.trial_days : 0}"></label>
        </div>
        <label class="field-row"><span>Order on this page</span><input class="field num" type="number" min="0" max="1000" id="pl-sort" value="${p ? p.sort : 0}" style="width:120px"></label>
        <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="pl-default" ${p && p.is_default ? 'checked' : ''} ${p && p.is_default ? 'disabled' : ''}> New sign-ups start on this plan</label>
        <p class="dim" style="font-size:12.5px;margin:0">${p ? `The key cannot change: ${num(p.firms)} firm(s) point at it. Changing seats here applies to new sign-ups and when you move a firm to this plan; firms already on it keep their own seat limit.` : 'The key is how firms point at the plan. Lower-case letters, digits and dashes.'}</p>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="submit" class="btn btn-primary">${p ? 'Save changes' : 'Add plan'}</button>
          ${p && !p.is_default ? '<button type="button" class="btn btn-danger" id="pl-delete">Delete</button>' : ''}
        </div>
      </form>`);
    if (!p) $('#pl-name').addEventListener('input', () => {
      if (!$('#pl-key').dataset.touched) $('#pl-key').value = $('#pl-name').value.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 30);
    });
    $('#pl-key').addEventListener('input', () => { $('#pl-key').dataset.touched = '1'; });
    const after = async (msg) => { toast(msg); closePanel(); await route(); };
    $('#pl-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const price = $('#pl-price').value;
      const json = {
        name: $('#pl-name').value, description: $('#pl-desc').value,
        seat_limit: Number($('#pl-seats').value), price_month: price === '' ? null : Number(price),
        trial_days: Number($('#pl-trial').value || 0), sort: Number($('#pl-sort').value || 0),
        is_default: $('#pl-default').checked,
      };
      if (!p) json.key = $('#pl-key').value;
      try {
        await api(p ? `/platform/plans/${p.id}` : '/platform/plans', { method: p ? 'PUT' : 'POST', json });
        await after(p ? 'Saved.' : 'Plan added.');
      } catch (err) { toast(err.message, 'error'); }
    });
    if ($('#pl-delete')) $('#pl-delete').addEventListener('click', async () => {
      if (!(await confirmBox('Delete plan?', `"${h(p.name)}" is removed. Firms must be moved off it first.`, 'Delete', true))) return;
      try { await api(`/platform/plans/${p.id}`, { method: 'DELETE' }); await after('Deleted.'); } catch (err) { toast(err.message, 'error'); }
    });
    $('#pl-name').focus();
  }

  async function pageAnnouncements() {
    setNav('announcements');
    setCrumbs([{ label: 'Announcements' }]);
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Announcements</h1><p>A banner at the top of the workspace, for every firm or one firm. Use it for planned maintenance, new features or changes people need to know about. People can close a banner on their own browser.</p></div>
        <div class="page-actions"><button type="button" class="btn btn-primary" id="a-new">New announcement</button></div>
      </div>
      <section class="card" id="a-card"><div class="skel" style="height:180px;margin:16px"></div></section>`;
    const [items, firms] = await Promise.all([api('/platform/announcements'), api('/platform/firms')]);
    $('#a-new').addEventListener('click', () => editAnnouncement(null, firms));
    $('#a-card').innerHTML = items.length ? `<div class="table-wrap"><table class="data">
      <thead><tr><th>Announcement</th><th>Shown to</th><th>From</th><th>Until</th><th>Status</th></tr></thead>
      <tbody>${items.map((a) => `<tr class="click" data-id="${a.id}">
        <td><div style="display:flex;gap:8px;align-items:center"><span class="tag">${A_LEVEL[a.level] || h(a.level)}</span><span style="font-weight:600">${h(a.title)}</span></div>${a.body ? `<div class="dim" style="font-size:12.5px;margin-top:4px">${h(a.body)}</div>` : ''}</td>
        <td>${a.firm_id ? `<a class="link" href="#/firms/${a.firm_id}" data-stop>${h(a.firm_name)}</a>` : 'Every firm'}</td>
        <td class="num">${new Date(a.starts_at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</td>
        <td class="num">${a.ends_at ? new Date(a.ends_at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '<span class="dim">Until ended</span>'}</td>
        <td><span class="pill ${A_PILL[a.state]}">${a.state === 'live' ? 'Live' : a.state === 'scheduled' ? 'Scheduled' : 'Ended'}</span></td>
      </tr>`).join('')}</tbody></table></div>`
      : '<div class="empty"><div class="t">No announcements yet</div>Post one to show a banner in every firm\'s workspace.</div>';
    $$('#a-card tbody tr').forEach((tr) => tr.addEventListener('click', (e) => {
      if (e.target.closest('[data-stop]')) return;
      editAnnouncement(items.find((a) => a.id === Number(tr.dataset.id)), firms);
    }));
  }

  function editAnnouncement(a, firms) {
    const ended = a && a.state === 'ended';
    openPanel('Announcement', a ? a.title : 'New announcement', `
      <form id="a-form" style="display:grid;gap:14px">
        <label class="field-row"><span>Title</span><input class="field" id="a-title" required minlength="3" maxlength="120" value="${h(a ? a.title : '')}" placeholder="Planned maintenance on Sunday"></label>
        <label class="field-row"><span>Details (optional)</span><textarea class="field" id="a-body" maxlength="1000" rows="3" style="resize:vertical;padding:8px 10px">${h(a ? a.body : '')}</textarea></label>
        <label class="field-row"><span>Type</span><select class="field" id="a-level">${Object.entries(A_LEVEL).map(([k, v]) => `<option value="${k}" ${a && a.level === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        <label class="field-row"><span>Shown to</span><select class="field" id="a-firm"><option value="">Every firm</option>${firms.map((f) => `<option value="${f.id}" ${a && a.firm_id === f.id ? 'selected' : ''}>${h(f.name)}</option>`).join('')}</select></label>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
          <label class="field-row"><span>Starts</span><input class="field" type="datetime-local" id="a-start" value="${localInput(a ? a.starts_at : null)}"></label>
          <label class="field-row"><span>Ends (optional)</span><input class="field" type="datetime-local" id="a-end" value="${localInput(a ? a.ends_at : null)}"></label>
        </div>
        <p class="dim" style="font-size:12.5px;margin:0">Leave Starts empty to show it now. Times are in your computer's time zone.</p>
        <section><h3 class="section-title">Preview</h3><div id="a-preview"></div></section>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button type="submit" class="btn btn-primary">${a ? 'Save changes' : 'Publish'}</button>
          ${a && !ended ? '<button type="button" class="btn" id="a-end-now">End now</button>' : ''}
          ${a ? '<button type="button" class="btn btn-danger" id="a-delete">Delete</button>' : ''}
        </div>
      </form>`);
    const preview = () => {
      const lvl = $('#a-level').value;
      const bg = lvl === 'info' ? 'var(--accent-soft)' : 'var(--warn-soft)';
      const fg = lvl === 'info' ? 'var(--accent-strong)' : 'var(--warn)';
      $('#a-preview').innerHTML = `<div style="display:flex;gap:10px;align-items:center;padding:10px 12px;border-radius:9px;background:${bg}">
        <span style="font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:${fg}">${A_LEVEL[lvl]}</span>
        <span><b>${h($('#a-title').value || 'Title')}</b> <span class="dim">${h($('#a-body').value)}</span></span></div>`;
    };
    ['#a-title', '#a-body', '#a-level'].forEach((sel) => $(sel).addEventListener('input', preview));
    preview();
    const after = async (msg) => { toast(msg); closePanel(); await route(); };
    $('#a-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const start = $('#a-start').value;
      const end = $('#a-end').value;
      const json = {
        title: $('#a-title').value, body: $('#a-body').value, level: $('#a-level').value,
        firm_id: $('#a-firm').value ? Number($('#a-firm').value) : null,
        starts_at: start ? new Date(start).toISOString() : null,
        ends_at: end ? new Date(end).toISOString() : null,
      };
      try {
        await api(a ? `/platform/announcements/${a.id}` : '/platform/announcements', { method: a ? 'PUT' : 'POST', json });
        await after(a ? 'Saved.' : 'Published.');
      } catch (err) { toast(err.message, 'error'); }
    });
    if ($('#a-end-now')) $('#a-end-now').addEventListener('click', async () => {
      try { await api(`/platform/announcements/${a.id}/end`, { method: 'POST' }); await after('Ended.'); } catch (err) { toast(err.message, 'error'); }
    });
    if ($('#a-delete')) $('#a-delete').addEventListener('click', async () => {
      if (!(await confirmBox('Delete announcement?', `"${h(a.title)}" is removed for good. To stop showing it but keep a record, use End now.`, 'Delete', true))) return;
      try { await api(`/platform/announcements/${a.id}`, { method: 'DELETE' }); await after('Deleted.'); } catch (err) { toast(err.message, 'error'); }
    });
    $('#a-title').focus();
  }

  // ---- System status
  const S_PILL = { ok: ['ok', 'Working'], warn: ['warn', 'Needs attention'], bad: ['bad', 'Problem'], info: ['plain', 'Optional'] };
  async function refreshSystemCount() {
    try {
      const sys = await api('/platform/system');
      const n = sys.checks.filter((c) => c.status === 'bad' || c.status === 'warn').length;
      const el = $('#nav-system-count');
      el.textContent = n;
      el.hidden = n === 0;
      const em = $('#nav-email-count');
      const failing = sys.ops ? sys.ops.emails_failed_7d + sys.ops.emails_gave_up_7d : 0;
      if (em) { em.textContent = failing; em.hidden = failing === 0; }
      return sys;
    } catch (_) { return null; }
  }
  async function pageSystem() {
    setNav('system');
    setCrumbs([{ label: 'System status' }]);
    skeleton();
    const sys = await refreshSystemCount();
    if (!sys) throw new Error('Could not read the system status.');
    const bad = sys.checks.filter((c) => c.status === 'bad').length;
    const warn = sys.checks.filter((c) => c.status === 'warn').length;
    const groups = [...new Set(sys.checks.map((c) => c.group))];
    content().innerHTML = `
      <div class="page-head">
        <div><h1>System status</h1><p>What this deployment is set up to do, read from the server's settings. Values such as passwords are never shown, only whether they are set. Change settings under Environment in your Render dashboard; the service restarts by itself.</p></div>
        <div class="page-actions"><button type="button" class="btn" id="s-refresh">${ICON.refresh}Check again</button></div>
      </div>
      <div class="callout ${bad ? '' : warn ? '' : 'ok'}" style="margin-bottom:16px;${bad ? 'background:var(--bad-soft);border-color:transparent' : warn ? 'background:var(--warn-soft);border-color:transparent' : ''}">
        <b>${bad ? `${bad} problem${bad === 1 ? '' : 's'} to fix` : warn ? `${warn} setting${warn === 1 ? '' : 's'} need${warn === 1 ? 's' : ''} attention` : 'Everything needed is set up.'}</b>
        <span class="dim"> · Version ${h(sys.version)} · ${h(sys.environment)} · ${h(sys.app_base_url)}</span>
      </div>
      <div class="grid two">
        <section class="card"><div class="card-head"><h2>Settings</h2></div>
          <div class="card-body" style="padding-top:0">${groups.map((g) => `
            <h3 class="section-title" style="margin-top:16px">${h(g)}</h3>
            <ul class="attention">${sys.checks.filter((c) => c.group === g).map((c) => `
              <li data-check="${h(c.key)}"><span class="sev ${c.status === 'ok' ? 'ok' : c.status === 'bad' ? 'high' : c.status === 'warn' ? 'medium' : 'none'}"></span>
                <div style="flex:1"><div class="t" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">${h(c.label)} <span class="pill ${S_PILL[c.status][0]}">${S_PILL[c.status][1]}</span></div>
                  <div class="items">${h(c.detail)}</div>
                  ${c.fix ? `<div class="items" style="margin-top:4px;color:var(--text-2)"><b>How:</b> ${h(c.fix)}</div>` : ''}
                  ${c.key === 'email' && (c.status === 'ok') ? '<div style="margin-top:8px"><button type="button" class="btn btn-sm" id="s-test-email">Send me a test email</button> <span class="dim" id="s-test-result" style="font-size:12.5px"></span></div>' : ''}
                </div></li>`).join('')}</ul>`).join('')}
          </div></section>
        <section class="card"><div class="card-head"><div><h2>Platform admins</h2><div class="sub">From PLATFORM_ADMIN_EMAILS</div></div></div>
          <div class="card-body">${sys.admins.length ? sys.admins.map((a) => `
            <div class="who" style="margin-bottom:12px">${avatar(a.name || a.email)}<div style="flex:1"><div class="nm">${h(a.name || 'No account yet')}</div><div class="em">${h(a.email)}</div></div>
              ${!a.has_account ? '<span class="pill warn">Not signed up</span>' : a.two_factor ? '<span class="pill ok">Two-factor on</span>' : '<span class="pill bad">No two-factor</span>'}</div>`).join('')
            : '<div class="dim">None named.</div>'}
            <p class="dim" style="font-size:12.5px;margin:4px 0 0">To add an admin, add their email to PLATFORM_ADMIN_EMAILS (comma separated). They sign up or sign in as usual, then turn on two-factor sign-in.</p>
          </div></section>
      </div>
      ${sys.ops ? `<div class="grid two" style="margin-top:16px">
        <section class="card" id="s-jobs"><div class="card-head"><div><h2>Background jobs</h2><div class="sub">Run every morning by the daily-jobs workflow in GitHub</div></div></div>
          <div class="table-wrap"><table class="data"><thead><tr><th>Job</th><th>Last run</th><th>Result</th></tr></thead><tbody>
          ${sys.ops.jobs.map((j) => `<tr data-job="${h(j.job)}">
            <td><div class="nm" style="font-weight:600">${h(j.label)}</div><div class="dim" style="font-size:12px">${h(j.job)}</div></td>
            <td>${j.status === 'never' ? '<span class="pill warn">Never run</span>' : `<span class="pill ${j.status === 'ok' ? 'ok' : j.status === 'failed' ? 'bad' : 'plain'}">${j.status === 'ok' ? 'OK' : j.status === 'failed' ? 'Failed' : 'Running'}</span> <span class="dim num">${when(j.last_at)}</span>`}</td>
            <td class="dim" style="font-size:12.5px">${j.status === 'failed' ? `<span style="color:var(--bad)">${h(j.error || '')}</span>` : j.result ? h(jobResult(j)) : ''}</td></tr>`).join('')}
          </tbody></table></div></section>
        <section class="card" id="s-errors"><div class="card-head"><div><h2>Recent errors</h2><div class="sub">Unhandled server errors, last 24 hours. Kept 30 days.</div></div></div>
          ${sys.ops.error_groups.length ? `<div class="table-wrap"><table class="data"><thead><tr><th>Where</th><th class="r">Count</th><th>Last</th></tr></thead><tbody>
            ${sys.ops.error_groups.map((g) => `<tr><td><div style="font-weight:600"><code>${h(g.method)} ${h(g.route)}</code></div>
              <div class="dim" style="font-size:12.5px">${h(g.error_type)}${g.last_message ? `: ${h(g.last_message)}` : ''}</div>
              ${g.last_request_id ? `<div class="dim" style="font-size:12px">Request ID <code>${h(g.last_request_id)}</code></div>` : ''}</td>
              <td class="r num">${num(g.count)}</td><td class="num dim" style="white-space:nowrap">${when(g.last_at)}</td></tr>`).join('')}
          </tbody></table></div>` : '<div class="card-body"><div class="dim">No unhandled errors in the last 24 hours.</div></div>'}
        </section>
      </div>` : ''}`;
    $('#s-refresh').addEventListener('click', () => route());
    const tb = $('#s-test-email');
    if (tb) tb.addEventListener('click', async () => {
      tb.disabled = true;
      $('#s-test-result').textContent = 'Sending...';
      try {
        const r = await api('/org/test-email', { method: 'POST' });
        $('#s-test-result').textContent = r.detail;
        $('#s-test-result').style.color = r.sent ? 'var(--accent-strong)' : 'var(--bad)';
      } catch (err) { $('#s-test-result').textContent = err.message; }
      tb.disabled = false;
    });
  }

  function jobResult(j) {
    const r = j.result || {};
    if (j.job === 'due-reminders') return `${num(r.sent || 0)} email(s) sent`;
    if (j.job === 'email-retry') return `${num(r.sent || 0)} of ${num(r.retried || 0)} resent${r.expired ? `, ${num(r.expired)} expired` : ''}`;
    if (j.job === 'retention-purge') {
      const removed = r.removed || {};
      const total = Object.values(removed).reduce((a, b) => a + Number(b || 0), 0);
      return `${num(total)} old record(s) removed`;
    }
    return '';
  }

  // ---- Email log (ADR 0053)
  const E_PILL = { sent: ['ok', 'Sent'], failed: ['warn', 'Will retry'], gave_up: ['bad', 'Gave up'], queued: ['plain', 'Sending'] };
  const E_KIND = { invite: 'Invite', reset: 'Password reset', reminder: 'Due reminder', support: 'Support', other: 'Other' };
  const emailUi = { state: 'all', q: '' };
  async function pageEmails(params) {
    setNav('emails');
    setCrumbs([{ label: 'Email log' }]);
    if (params.get('state')) emailUi.state = params.get('state');
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Email log</h1><p>Every email the platform sends: invites, password resets, reminders and support replies. Failures are retried after 5, 15 and 60 minutes, then 6 hours; after 5 tries the email is given up. What the email said is not kept once it is sent, because it can hold sign-in links.</p></div>
        <div class="page-actions"><button type="button" class="btn" id="e-retry-due">Retry due now</button></div>
      </div>
      <section class="card">
        <div class="toolbar">
          <input type="search" class="field search-field" id="e-q" placeholder="Search address or subject" value="${h(emailUi.q)}" aria-label="Search email">
          <div class="chips" id="e-chips"></div>
        </div>
        <div id="e-table"><div class="skel" style="height:200px;margin:16px"></div></div>
      </section>`;
    const draw = async () => {
      const log = await api(`/platform/emails?state=${emailUi.state}${emailUi.q ? `&q=${encodeURIComponent(emailUi.q)}` : ''}`);
      const c = log.counts;
      $('#e-chips').innerHTML = [['all', 'All', c.sent + c.failed + c.gave_up + c.queued], ['sent', 'Sent', c.sent], ['failed', 'Will retry', c.failed], ['gave_up', 'Gave up', c.gave_up]].map(([k, l, n]) =>
        `<button type="button" class="chip ${emailUi.state === k ? 'on' : ''}" data-chip="${k}">${l} <span class="n">${num(n)}</span></button>`).join('');
      $$('#e-chips [data-chip]').forEach((b) => b.addEventListener('click', () => { emailUi.state = b.dataset.chip; draw(); }));
      $('#e-table').innerHTML = log.items.length ? `<div class="table-wrap"><table class="data">
        <thead><tr><th>To</th><th>Email</th><th>Firm</th><th>Status</th><th>Tries</th><th>When</th><th></th></tr></thead>
        <tbody>${log.items.map((e) => `<tr data-email="${e.id}">
          <td>${h(e.to)}</td>
          <td><div style="font-weight:600">${h(e.subject)}</div><div class="dim" style="font-size:12px">${E_KIND[e.kind] || h(e.kind)}</div>
            ${e.last_error && e.status !== 'sent' ? `<div style="font-size:12px;color:var(--bad)">${h(e.last_error)}</div>` : ''}</td>
          <td>${e.firm_id ? `<a class="link" href="#/firms/${e.firm_id}">${h(e.firm_name || '')}</a>` : '<span class="dim">Platform</span>'}</td>
          <td><span class="pill ${E_PILL[e.status][0]}">${E_PILL[e.status][1]}</span>${e.status === 'failed' && e.next_attempt_at ? `<div class="dim" style="font-size:12px">Next try ${when(e.next_attempt_at)}</div>` : ''}</td>
          <td class="num">${e.attempts}</td>
          <td class="num dim" title="${h(e.created_at || '')}">${when(e.created_at)}</td>
          <td class="r">${e.can_retry ? `<button type="button" class="btn btn-sm" data-retry="${e.id}">Retry</button>` : ''}</td>
        </tr>`).join('')}</tbody></table></div>
        <div class="table-foot"><span>Latest ${num(log.items.length)} · counts are for the last 30 days</span></div>`
        : '<div class="empty"><div class="t">No email here</div>Emails appear as soon as the platform sends one.</div>';
      $$('[data-retry]').forEach((b) => b.addEventListener('click', async () => {
        b.disabled = true;
        try {
          const r = await api(`/platform/emails/${b.dataset.retry}/retry`, { method: 'POST' });
          toast(r.status === 'sent' ? 'Sent.' : `Still failing: ${r.last_error || 'unknown error'}`, r.status === 'sent' ? undefined : 'error');
          await draw();
        } catch (err) { toast(err.message, 'error'); b.disabled = false; }
      }));
    };
    $('#e-retry-due').addEventListener('click', async () => {
      try {
        const r = await api('/platform/emails/retry-due', { method: 'POST' });
        toast(r.retried || r.expired ? `${r.sent} of ${r.retried} resent${r.expired ? `; ${r.expired} expired` : ''}.` : 'Nothing is due for a retry.');
        await draw();
      } catch (err) { toast(err.message, 'error'); }
    });
    let t;
    $('#e-q').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { emailUi.q = e.target.value.trim(); draw(); }, 200); });
    await draw();
  }

  // ---- Admin log
  async function pageLog() {
    setNav('log');
    setCrumbs([{ label: 'Admin log' }]);
    content().innerHTML = `
      <div class="page-head">
        <div><h1>Admin log</h1><p>Every change made from this console. Each entry also appears in the affected firm's own activity trail.</p></div>
        <div class="page-actions"><button type="button" class="btn" id="l-export">${ICON.download}Export CSV</button></div>
      </div>
      <section class="card" id="l-card"><div class="skel" style="height:200px;margin:16px"></div></section>`;
    const events = await api('/platform/audit?limit=500');
    $('#l-card').innerHTML = events.length ? `<div class="table-wrap"><table class="data">
      <thead><tr><th style="width:180px">When</th><th style="width:240px">Firm</th><th>Change</th></tr></thead>
      <tbody>${events.map((e) => `<tr><td class="num" title="${h(e.at)}">${when(e.at)}<div class="dim" style="font-size:12px">${date(e.at)}</div></td>
        <td><a class="link" href="#/firms/${e.firm_id}">${h(e.firm_name)}</a></td><td>${h(e.summary)}</td></tr>`).join('')}</tbody></table></div>
      <div class="table-foot"><span>${num(events.length)} entr${events.length === 1 ? 'y' : 'ies'}</span></div>`
      : '<div class="empty"><div class="t">No admin actions yet</div>Changes you make to firms and users appear here.</div>';
    $('#l-export').addEventListener('click', () => downloadCsv(`admin-log-${new Date().toISOString().slice(0, 10)}.csv`,
      ['When', 'Firm', 'Change'], events.map((e) => [e.at, e.firm_name, e.summary])));
  }

  // ------------------------------------------------------------------ quick search (Ctrl+K)
  const PAGES = [
    ['Overview', '#/overview', 'Growth, active users and what needs attention'],
    ['Firms', '#/firms', 'Every firm, plans and seats'],
    ['Users', '#/users', 'Everyone in every firm'],
    ['Support', '#/support', 'Ticket queue'],
    ['Admin log', '#/log', 'Changes made from this console'],
    ['Plans', '#/plans', 'Seats, prices and trials'],
    ['Trials', '#/firms?status=trial', 'Firms on a free trial'],
    ['Email log', '#/emails', 'Sent and failed email, retry'],
    ['Announcements', '#/announcements', 'Banners in the workspace'],
    ['System status', '#/system', 'Which settings are working'],
    ['Users locked out', '#/users?status=locked', 'Filtered list'],
    ['Users without two-factor', '#/users?status=no2fa', 'Filtered list'],
    ['Tickets over 24 hours', '#/support?view=overdue', 'Filtered queue'],
    ['Back to workspace', '/ui/', 'Your firm\'s workspace'],
  ];
  const pal = { items: [], active: 0, seq: 0, timer: null };
  function openPalette(initial = '') {
    $('#palette').hidden = false;
    const input = $('#palette-q');
    input.value = initial;
    input.focus();
    input.select();
    paletteSearch();
  }
  function closePalette() { $('#palette').hidden = true; }
  function paletteDraw() {
    const list = $('#palette-list');
    if (!pal.items.length) { list.innerHTML = '<div class="palette-empty">No matches.</div>'; return; }
    let group = '';
    list.innerHTML = pal.items.map((it, i) => {
      const head = it.group !== group ? `<div class="palette-group">${h(it.group)}</div>` : '';
      group = it.group;
      return `${head}<a class="palette-item ${i === pal.active ? 'on' : ''}" role="option" aria-selected="${i === pal.active}" href="${it.href}" data-i="${i}">
        ${it.avatar ? avatar(it.title, it.square ? 'sq' : '') : '<span class="palette-ico">' + ICON.chevron + '</span>'}
        <span class="palette-text"><span class="t">${h(it.title)}</span><span class="s">${h(it.subtitle)}</span></span></a>`;
    }).join('');
    const on = $('.palette-item.on', list);
    if (on) on.scrollIntoView({ block: 'nearest' });
    $$('.palette-item', list).forEach((a) => a.addEventListener('mousemove', () => {
      if (pal.active !== Number(a.dataset.i)) { pal.active = Number(a.dataset.i); paletteDraw(); }
    }));
    $$('.palette-item', list).forEach((a) => a.addEventListener('click', () => closePalette()));
  }
  function paletteSearch() {
    const q = $('#palette-q').value.trim();
    const ql = q.toLowerCase();
    const pages = PAGES.filter(([t, , d]) => !ql || t.toLowerCase().includes(ql) || d.toLowerCase().includes(ql))
      .map(([title, href, subtitle]) => ({ group: 'Pages', title, href, subtitle }));
    pal.items = pages.slice(0, q ? 4 : PAGES.length);
    pal.active = 0;
    paletteDraw();
    clearTimeout(pal.timer);
    if (!q) return;
    const mine = ++pal.seq;
    pal.timer = setTimeout(async () => {
      let r;
      try { r = await api(`/platform/search?q=${encodeURIComponent(q)}`); } catch (_) { return; }
      if (mine !== pal.seq) return; // a newer search is on its way
      pal.items = [
        ...r.firms.map((x) => ({ group: 'Firms', title: x.title, subtitle: x.subtitle, href: `#/firms/${x.id}`, avatar: true, square: true })),
        ...r.users.map((x) => ({ group: 'Users', title: x.title, subtitle: x.subtitle, href: `#/users?q=${encodeURIComponent(x.subtitle.split(' · ')[0])}`, avatar: true })),
        ...r.tickets.map((x) => ({ group: 'Support tickets', title: x.title, subtitle: x.subtitle, href: `#/support/${x.id}` })),
        ...pages.slice(0, 3),
      ];
      pal.active = 0;
      paletteDraw();
    }, 140);
  }
  function bindPalette() {
    const input = $('#palette-q');
    input.addEventListener('input', paletteSearch);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!pal.items.length) return;
        pal.active = (pal.active + (e.key === 'ArrowDown' ? 1 : -1) + pal.items.length) % pal.items.length;
        paletteDraw();
      } else if (e.key === 'Enter') {
        e.preventDefault();
        const it = pal.items[pal.active];
        if (!it) return;
        closePalette();
        if (it.href.startsWith('#')) {
          if (it.href.startsWith('#/users?q=')) { usersUi.q = decodeURIComponent(it.href.slice(10)); usersUi.status = 'all'; }
          if (location.hash === it.href) route(); else location.hash = it.href;
        } else {
          location.href = it.href;
        }
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closePalette();
      }
    });
    $('#palette').addEventListener('mousedown', (e) => { if (e.target.id === 'palette') closePalette(); });
    const g = $('#global-search');
    g.readOnly = true;
    g.addEventListener('focus', () => { g.blur(); openPalette(); });
    g.addEventListener('click', () => openPalette());
    if (/Mac|iPhone|iPad/.test(navigator.platform)) $('#search-kbd').textContent = '\u2318 K';
  }

  // ------------------------------------------------------------------ router
  async function route() {
    closePanel();
    const raw = location.hash.replace(/^#\/?/, '') || 'overview';
    const [path, query] = raw.split('?');
    const parts = path.split('/').filter(Boolean);
    const params = new URLSearchParams(query || '');
    try {
      if (parts[0] === 'firms' && parts[1]) await pageFirm(Number(parts[1]), parts[2]);
      else if (parts[0] === 'firms') await pageFirms(params);
      else if (parts[0] === 'users') await pageUsers(params);
      else if (parts[0] === 'support' && parts[1]) await pageTicket(Number(parts[1]));
      else if (parts[0] === 'support') await pageSupport(params);
      else if (parts[0] === 'log') await pageLog();
      else if (parts[0] === 'plans') await pagePlans();
      else if (parts[0] === 'emails') await pageEmails(params);
      else if (parts[0] === 'announcements') await pageAnnouncements();
      else if (parts[0] === 'system') await pageSystem();
      else await pageOverview();
      // Replay the page's entrance.
      const c = content();
      c.classList.toggle('page-enter', false);
      void c.offsetWidth;
      c.classList.add('page-enter');
      document.body.dataset.ready = '1';
    } catch (err) {
      if (err.status === 401 || err.status === 404) return gate(err.status === 401);
      content().innerHTML = `<div class="empty"><div class="t">Could not load this page</div>${h(err.message)}</div>`;
    }
  }

  function gate(signedOut) {
    $('#console').hidden = true;
    $('#gate').hidden = false;
    if (signedOut) {
      $('#gate-msg').textContent = 'Sign in first, with the account named as a platform admin.';
      $('#gate .btn').setAttribute('href', '/ui/#login');
      $('#gate .btn').textContent = 'Sign in';
    } else {
      $('#gate-msg').textContent = 'This console is for the people who run this GST Copilot deployment. On a live server, platform admins also need two-factor sign-in turned on.';
    }
  }

  async function boot() {
    try {
      state.me = await api('/auth/me');
    } catch (err) {
      return gate(true);
    }
    if (!state.me.platform_admin) return gate(false);
    $('#console').hidden = false;
    $('#me').innerHTML = `${avatar(state.me.user.full_name)}<span class="name">${h(state.me.user.full_name)}</span>`;
    $('#panel-close').addEventListener('click', closePanel);
    $('#scrim').addEventListener('click', closePanel);
    // Sidebar: collapses to icons on wide screens (remembered, Ctrl+B); a drawer on phones.
    const consoleEl = $('#console');
    const narrow = window.matchMedia('(max-width: 820px)');
    $$('#sidebar .nav-item').forEach((a) => { if (!a.title) a.title = a.textContent.trim().replace(/\s+\d+$/, ''); });
    const setMini = (mini, remember) => {
      consoleEl.classList.toggle('mini', mini);
      $('#collapse-btn').setAttribute('aria-expanded', String(!mini));
      $('#collapse-btn').title = `${mini ? 'Expand' : 'Collapse'} sidebar (Ctrl+B)`;
      $('.collapse-label').textContent = mini ? 'Expand' : 'Collapse';
      if (remember) localStorage.setItem('gstc.console.sidebar', mini ? 'mini' : 'full');
    };
    setMini(localStorage.getItem('gstc.console.sidebar') === 'mini', false);
    $('#collapse-btn').addEventListener('click', () => setMini(!consoleEl.classList.contains('mini'), true));
    const sideScrim = $('#side-scrim');
    const setDrawer = (open) => {
      $('#sidebar').classList.toggle('open', open);
      sideScrim.hidden = !open;
      $('#menu-btn').setAttribute('aria-expanded', String(open));
    };
    $('#menu-btn').addEventListener('click', () => setDrawer(!$('#sidebar').classList.contains('open')));
    sideScrim.addEventListener('click', () => setDrawer(false));
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && $('#sidebar').classList.contains('open')) setDrawer(false);
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'b' && !/input|textarea|select/i.test(e.target.tagName)) {
        e.preventDefault();
        if (narrow.matches) setDrawer(!$('#sidebar').classList.contains('open'));
        else setMini(!consoleEl.classList.contains('mini'), true);
      }
    });
    $('#theme-btn').addEventListener('click', () => {
      const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      localStorage.setItem('gst_theme', next);
    });
    bindPalette();
    document.addEventListener('keydown', (e) => {
      if ((e.key === 'k' || e.key === 'K') && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        if ($('#palette').hidden) openPalette(); else closePalette();
        return;
      }
      if (!$('#palette').hidden) return;
      if (e.key === 'Escape' && !$('#panel').hidden) closePanel();
      if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
        e.preventDefault();
        openPalette();
      }
    });
    window.addEventListener('hashchange', route);
    refreshSupportCount();
    refreshSystemCount();
    await route();
  }

  boot();
})();
