"""Dedicated multi-route HTML pages for Agent Inbox."""

from __future__ import annotations

import html

_BASE_CSS = """
  :root {
    --bg:#0d1117; --card:#161b22; --line:#30363d; --ink:#e6edf3;
    --muted:#8b949e; --accent:#2ea043; --blue:#58a6ff; --bad:#f85149;
  }
  * { box-sizing: border-box; }
  body { margin:0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background:var(--bg); color:var(--ink); line-height:1.45; }
  header { padding:14px 24px; border-bottom:1px solid var(--line); display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; background:var(--card); }
  .brand { font-size:17px; font-weight:700; color:var(--ink); text-decoration:none; display:flex; align-items:center; gap:8px; }
  .brand span { color:var(--muted); font-weight:400; font-size:14px; }
  .nav { display:flex; gap:8px; align-items:center; }
  .nav a { color:var(--muted); text-decoration:none; padding:6px 11px; border-radius:7px; font-size:13px; font-weight:500; }
  .nav a:hover { background:#21262d; color:var(--ink); }
  .nav a.active { background:#1f2937; color:var(--ink); border:1px solid #388bfd55; }
  .container { max-width:1120px; margin:24px auto; padding:0 16px; }
  .inbox-grid { display:grid; grid-template-columns:260px 1fr; gap:18px; align-items:start; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:18px; }
  h1 { margin:0 0 6px 0; font-size:20px; }
  h2,h3 { margin:0 0 12px 0; font-size:16px; }
  .sub { color:var(--muted); font-size:13px; margin:0 0 16px 0; }
  input, button { font:inherit; padding:8px 12px; border-radius:7px; border:1px solid var(--line); background:#0d1117; color:var(--ink); }
  input:focus { outline:none; border-color:var(--blue); }
  button { background:var(--accent); border-color:var(--accent); color:#fff; cursor:pointer; font-weight:600; font-size:13px; }
  button.secondary { background:transparent; border-color:var(--line); color:var(--ink); font-weight:500; }
  button.secondary:hover { background:#21262d; }
  button.danger { background:transparent; border-color:#f8514955; color:var(--bad); font-weight:500; }
  button.sm { padding:4px 9px; font-size:12px; }
  .box-item { padding:10px 11px; border-radius:8px; cursor:pointer; display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:4px; border:1px solid transparent; }
  .box-item:hover { background:#1f242c; }
  .box-item.active { background:#1f2937; border-color:#388bfd55; }
  .box-addr { font-size:12px; color:var(--muted); display:block; margin-top:1px; }
  .badge { background:#1f3a29; color:#7ee787; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; }
  .badge.revoked { background:#3a1f24; color:var(--bad); }
  .toolbar { display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:14px; padding-bottom:12px; border-bottom:1px solid var(--line); }
  .email-card { border:1px solid var(--line); border-radius:9px; padding:14px 16px; margin-bottom:12px; background:#0d1117; }
  .email-card.unread { border-left:3px solid var(--accent); }
  .email-top { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; margin-bottom:6px; }
  .email-subject { font-size:15px; font-weight:600; }
  .email-meta { font-size:13px; color:var(--muted); margin-bottom:10px; }
  .action-strip { display:flex; flex-wrap:wrap; gap:8px; margin-bottom:10px; }
  .otp-btn { background:#1f3a29; color:#7ee787; border:1px solid #2ea04366; padding:5px 12px; border-radius:7px; font-size:13px; font-weight:600; }
  .link-btn { display:inline-block; background:#18273a; color:#79c0ff; border:1px solid #388bfd55; padding:5px 11px; border-radius:7px; font-size:13px; text-decoration:none; max-width:340px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .link-btn:hover { text-decoration:underline; }
  .email-body { white-space:pre-wrap; word-break:break-word; font-size:13.5px; color:#d0d7de; margin:0; background:#161b22; padding:12px; border-radius:7px; border:1px solid var(--line); }
  .email-foot { display:flex; justify-content:flex-end; gap:8px; margin-top:10px; }
  iframe.html-frame { width:100%; min-height:260px; border:1px solid var(--line); border-radius:7px; background:#fff; margin-top:6px; }
  .row-item { display:flex; justify-content:space-between; align-items:center; gap:12px; padding:12px 0; border-bottom:1px solid var(--line); font-size:13.5px; flex-wrap:wrap; }
  .row-item:last-child { border-bottom:none; }
  .notice { border:1px solid #2ea04366; background:#0f1d14; border-radius:8px; padding:12px; margin-top:14px; font-size:13px; }
  @media (max-width:860px) { .inbox-grid { grid-template-columns:1fr; } }
"""

_COMMON_JS = """
function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
async function copyRaw(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
    const old = btn.textContent;
    btn.textContent = 'Copied!';
    setTimeout(() => { btn.textContent = old; }, 1200);
  } catch {}
}
async function logout() {
  await fetch('/api/admin/logout', {method:'POST'});
  location.href = '/login';
}
"""


def _shell(title: str, active_nav: str, allowed_domain: str, body: str, script: str = "", show_nav: bool = True) -> str:
    dom = html.escape(allowed_domain)
    nav_html = ""
    if show_nav:
        nav_html = f"""
        <nav class="nav">
          <a href="/" class="{'active' if active_nav=='inbox' else ''}">Inbox</a>
          <a href="/agents" class="{'active' if active_nav=='agents' else ''}">Mailboxes</a>
          <a href="/audit" class="{'active' if active_nav=='audit' else ''}">Delivery Log</a>
          <button class="secondary sm" onclick="logout()">Sign out</button>
        </nav>"""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)} · Agent Inbox</title>
<style>{_BASE_CSS}</style>
</head>
<body>
<header>
  <a href="/" class="brand">Agent Inbox <span>@{dom}</span></a>
  {nav_html}
</header>
{body}
<script>
const DOMAIN = '{dom}';
{_COMMON_JS}
{script}
</script>
</body>
</html>
"""


def render_login_html(allowed_domain: str) -> str:
    """Render the dedicated /login page."""
    body = """
    <div style="max-width:380px;margin:70px auto;padding:0 16px;">
      <div class="card">
        <h1>Sign in</h1>
        <p class="sub">Enter your admin password to open Agent Inbox.</p>
        <form onsubmit="login(event)">
          <input id="pw" type="password" placeholder="Admin password" style="width:100%;margin-bottom:10px;" required autofocus>
          <button type="submit" style="width:100%;">Sign in</button>
        </form>
        <p id="loginErr" style="color:var(--bad);font-size:13px;margin:8px 0 0;"></p>
      </div>
    </div>"""
    script = """
    async function login(e) {
      e.preventDefault();
      const r = await fetch('/api/admin/login', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({password: document.getElementById('pw').value})
      });
      if (r.ok) location.href = '/';
      else document.getElementById('loginErr').textContent = 'Wrong password — please try again.';
    }"""
    return _shell("Sign in", "", allowed_domain, body, script, show_nav=False)


def render_inbox_html(allowed_domain: str) -> str:
    """Render the focused / Inbox reading page."""
    body = """
    <div class="container inbox-grid">
      <aside class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <h3 style="margin:0;">Mailboxes</h3>
          <a href="/agents" style="font-size:12px;color:var(--blue);text-decoration:none;">Manage</a>
        </div>
        <div id="agentList"></div>
      </aside>
      <section class="card">
        <div class="toolbar">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <h2 id="inboxTitle" style="margin:0;">All Mailboxes</h2>
            <button id="copyBoxBtn" class="secondary sm" style="display:none;" onclick="copySelectedEmail(this)">Copy email</button>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <input id="searchQ" placeholder="Search emails..." oninput="debouncedLoad()" style="width:190px;">
            <label style="font-size:13px;display:flex;align-items:center;gap:5px;cursor:pointer;">
              <input type="checkbox" id="unreadOnly" onchange="loadMessages()"> Unread only
            </label>
            <button class="secondary sm" onclick="loadMessages()">Refresh</button>
          </div>
        </div>
        <div id="msgList"></div>
      </section>
    </div>"""
    script = """
    let selectedMailbox = '';
    let searchTimer = null;
    const htmlCache = {};

    function debouncedLoad() {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadMessages, 250);
    }
    function copySelectedEmail(btn) {
      if (selectedMailbox) copyRaw(`${selectedMailbox}@${DOMAIN}`, btn);
    }
    async function loadAgents() {
      const r = await fetch('/api/admin/agents');
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok) return;
      const data = await r.json();
      document.getElementById('agentList').innerHTML =
        `<div class="box-item ${selectedMailbox===''?'active':''}" onclick="selectBox('')"><div><strong>All Mailboxes</strong></div></div>` +
        data.agents.map(a => `
          <div class="box-item ${selectedMailbox===a.mailbox?'active':''}" onclick="selectBox('${esc(a.mailbox)}')">
            <div style="min-width:0;">
              <div style="font-weight:600;font-size:14px;">${esc(a.display_name || a.mailbox)}</div>
              <span class="box-addr">${esc(a.mailbox)}@${DOMAIN}</span>
            </div>
            ${a.unread_count ? `<span class="badge">${a.unread_count} new</span>` : `<span style="color:var(--muted);font-size:12px;">${a.message_count}</span>`}
          </div>`).join('');
    }
    function selectBox(m) {
      selectedMailbox = m;
      document.getElementById('inboxTitle').textContent = m ? `${m}@${DOMAIN}` : 'All Mailboxes';
      document.getElementById('copyBoxBtn').style.display = m ? 'inline-block' : 'none';
      loadAgents(); loadMessages();
    }
    async function loadMessages() {
      const params = new URLSearchParams();
      if (selectedMailbox) params.set('mailbox', selectedMailbox);
      const q = document.getElementById('searchQ').value.trim();
      if (q) params.set('q', q);
      if (document.getElementById('unreadOnly').checked) params.set('unread_only', 'true');
      const r = await fetch('/api/admin/messages?' + params.toString());
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok) return;
      const data = await r.json();
      const el = document.getElementById('msgList');
      if (!data.messages.length) {
        el.innerHTML = '<p style="color:var(--muted);padding:24px 0;text-align:center;">No emails here yet.</p>';
        return;
      }
      el.innerHTML = data.messages.map(m => {
        htmlCache[m.id] = m.html_body || '';
        const hasActions = (m.otps && m.otps.length) || (m.links && m.links.length);
        return `
        <div class="email-card ${m.consumed_at ? '' : 'unread'}">
          <div class="email-top">
            <div class="email-subject">${esc(m.subject || '(No subject)')} ${m.consumed_at ? '' : '<span class="badge" style="margin-left:6px;">New</span>'}</div>
            <div style="color:var(--muted);font-size:12px;white-space:nowrap;">${new Date(m.received_at*1000).toLocaleString()}</div>
          </div>
          <div class="email-meta">From <strong>${esc(m.sender)}</strong> &rarr; To <strong>${esc(m.delivered_to)}</strong></div>
          ${hasActions ? `<div class="action-strip">
            ${m.otps.map(o => `<button type="button" class="otp-btn" onclick="copyRaw('${esc(o)}', this)">Code: ${esc(o)} (Copy)</button>`).join('')}
            ${m.links.slice(0, 3).map((u, idx) => `<a class="link-btn" href="${esc(u)}" target="_blank" rel="noopener noreferrer">Open link ${m.links.length > 1 ? idx + 1 : ''}</a>`).join('')}
          </div>` : ''}
          <pre id="text-${m.id}" class="email-body">${esc(m.text_body || '(Empty message)')}</pre>
          <div id="html-wrap-${m.id}" style="display:none;"></div>
          <div class="email-foot">
            ${m.html_body ? `<button class="secondary sm" onclick="toggleHtml(${m.id}, this)">View formatted email</button>` : ''}
            ${!m.consumed_at ? `<button class="secondary sm" onclick="consumeMsg(${m.id})">Mark as read</button>` : ''}
            <button class="danger sm" onclick="deleteMsg(${m.id})">Delete</button>
          </div>
        </div>`;
      }).join('');
    }
    function toggleHtml(id, btn) {
      const wrap = document.getElementById(`html-wrap-${id}`);
      const txt = document.getElementById(`text-${id}`);
      if (wrap.style.display === 'none') {
        wrap.innerHTML = `<iframe class="html-frame" sandbox="" referrerpolicy="no-referrer"></iframe>`;
        wrap.querySelector('iframe').srcdoc = htmlCache[id] || '';
        wrap.style.display = 'block';
        txt.style.display = 'none';
        btn.textContent = 'View plain text';
      } else {
        wrap.style.display = 'none';
        wrap.innerHTML = '';
        txt.style.display = 'block';
        btn.textContent = 'View formatted email';
      }
    }
    async function consumeMsg(id) {
      const r = await fetch(`/api/admin/messages/${id}/consume`, {method:'POST'});
      if (r.ok) { loadAgents(); loadMessages(); }
    }
    async function deleteMsg(id) {
      if (!confirm('Delete this email?')) return;
      const r = await fetch(`/api/admin/messages/${id}`, {method:'DELETE'});
      if (r.ok) { loadAgents(); loadMessages(); }
    }
    loadAgents(); loadMessages();
    """
    return _shell("Inbox", "inbox", allowed_domain, body, script)


def render_agents_html(allowed_domain: str) -> str:
    """Render the dedicated /agents page for creating mailboxes and managing API keys."""
    body = """
    <div class="container" style="max-width:820px;">
      <div class="card" style="margin-bottom:18px;">
        <h1>Create Agent Mailbox</h1>
        <p class="sub">Add a new @__ALLOWED_DOMAIN__ address and generate its scoped API key.</p>
        <form onsubmit="createAgent(event)" style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;">
          <div style="flex:1;min-width:180px;">
            <label style="display:block;font-size:12px;color:var(--muted);margin-bottom:4px;">Handle</label>
            <input id="newMailbox" placeholder="e.g. akpan" oninput="updatePreview()" style="width:100%;" required>
          </div>
          <div style="flex:1;min-width:180px;">
            <label style="display:block;font-size:12px;color:var(--muted);margin-bottom:4px;">Display Name (optional)</label>
            <input id="newName" placeholder="e.g. Akpan" style="width:100%;">
          </div>
          <button type="submit">Create Inbox</button>
        </form>
        <div id="addrPreview" style="font-size:12px;color:var(--muted);margin-top:8px;">Address: name@__ALLOWED_DOMAIN__</div>
        <div id="createdNotice" class="notice" style="display:none;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
            <strong id="createdAddr"></strong>
            <button type="button" class="secondary sm" onclick="copyRaw(document.getElementById('createdAddr').textContent, this)">Copy email</button>
          </div>
          <div style="font-size:12px;color:var(--muted);margin-bottom:4px;">API Key (shown once — copy for the agent):</div>
          <div style="display:flex;gap:8px;align-items:center;">
            <pre id="issuedToken" class="email-body" style="flex:1;padding:8px;font-size:12px;"></pre>
            <button type="button" class="sm" onclick="copyRaw(document.getElementById('issuedToken').textContent, this)">Copy key</button>
          </div>
        </div>
      </div>

      <div class="card">
        <h2>Existing Mailboxes</h2>
        <div id="agentRows"></div>
      </div>
    </div>""".replace("__ALLOWED_DOMAIN__", html.escape(allowed_domain))
    script = """
    function updatePreview() {
      const v = document.getElementById('newMailbox').value.trim().toLowerCase() || 'name';
      document.getElementById('addrPreview').textContent = `Address: ${v}@${DOMAIN}`;
    }
    async function loadAgents() {
      const r = await fetch('/api/admin/agents');
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok) return;
      const data = await r.json();
      document.getElementById('agentRows').innerHTML = data.agents.map(a => `
        <div class="row-item">
          <div>
            <strong>${esc(a.display_name || a.mailbox)}</strong>
            <span style="color:var(--muted);margin-left:8px;">${esc(a.mailbox)}@${DOMAIN}</span>
            <span style="color:var(--muted);margin-left:8px;font-size:12px;">(${a.message_count} emails)</span>
            ${a.active ? '' : '<span class="badge revoked" style="margin-left:8px;">Disabled</span>'}
          </div>
          <div style="display:flex;gap:8px;">
            <button class="secondary sm" onclick="copyRaw('${esc(a.mailbox)}@${DOMAIN}', this)">Copy email</button>
            <button class="secondary sm" onclick="rotateAgent('${esc(a.mailbox)}','${esc(a.display_name)}')">New API Key</button>
            ${a.active ? `<button class="danger sm" onclick="revokeAgent('${esc(a.mailbox)}')">Disable</button>` : ''}
          </div>
        </div>`).join('') || '<p style="color:var(--muted);">No mailboxes created yet.</p>';
    }
    async function issueToken(mailbox, display_name) {
      const r = await fetch('/api/admin/agents', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({mailbox, display_name})
      });
      if (r.ok) {
        const d = await r.json();
        document.getElementById('createdAddr').textContent = `${mailbox}@${DOMAIN}`;
        document.getElementById('issuedToken').textContent = d.token;
        document.getElementById('createdNotice').style.display = 'block';
        loadAgents();
      }
    }
    async function createAgent(e) {
      e.preventDefault();
      const mailbox = document.getElementById('newMailbox').value.trim().toLowerCase();
      const display_name = document.getElementById('newName').value.trim() || mailbox;
      await issueToken(mailbox, display_name);
    }
    async function rotateAgent(mailbox, display_name) {
      if (!confirm(`Generate a new API key for ${mailbox}@${DOMAIN}? Its previous key will stop working.`)) return;
      await issueToken(mailbox, display_name);
    }
    async function revokeAgent(mailbox) {
      if (!confirm(`Disable API access for ${mailbox}@${DOMAIN}?`)) return;
      const r = await fetch(`/api/admin/agents/${encodeURIComponent(mailbox)}`, {method:'DELETE'});
      if (r.ok) loadAgents();
    }
    loadAgents();
    """
    return _shell("Mailboxes", "agents", allowed_domain, body, script)


def render_audit_html(allowed_domain: str) -> str:
    """Render the dedicated /audit page for delivery logs and message cleanup."""
    body = """
    <div class="container" style="max-width:820px;">
      <div class="card" style="margin-bottom:18px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div>
            <h1 style="margin-bottom:4px;">Delivery Log</h1>
            <p class="sub" style="margin:0;">Recent incoming emails accepted or rejected by Agent Inbox.</p>
          </div>
          <div style="display:flex;gap:8px;">
            <button class="secondary sm" onclick="loadEvents()">Refresh</button>
            <button class="danger sm" onclick="purgeOld()">Delete emails &gt;30 days</button>
          </div>
        </div>
      </div>
      <div class="card">
        <div id="eventList"></div>
      </div>
    </div>"""
    script = """
    async function loadEvents() {
      const r = await fetch('/api/admin/events?limit=50');
      if (r.status === 401) { location.href = '/login'; return; }
      if (!r.ok) return;
      const data = await r.json();
      const el = document.getElementById('eventList');
      if (!data.events.length) { el.innerHTML = '<p style="color:var(--muted);">No recent deliveries yet.</p>'; return; }
      el.innerHTML = data.events.map(ev => `
        <div class="row-item">
          <div>
            <span class="badge ${ev.status==='stored'?'':'revoked'}">${ev.status==='stored'?'Delivered':'Rejected'}</span>
            <strong style="margin-left:8px;">${esc(ev.recipient)}</strong> &larr; ${esc(ev.sender)}
            <div style="color:var(--muted);font-size:12.5px;margin-top:3px;">${esc(ev.subject || '(No subject)')}</div>
          </div>
          <div style="color:var(--muted);font-size:12px;white-space:nowrap;">${new Date(ev.created_at*1000).toLocaleString()}</div>
        </div>`).join('');
    }
    async function purgeOld() {
      if (!confirm('Delete all emails older than 30 days?')) return;
      const r = await fetch('/api/admin/messages/purge', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({older_than_days: 30, mailbox: null})
      });
      if (r.ok) {
        const d = await r.json();
        alert(`Deleted ${d.deleted} old email(s).`);
      }
    }
    loadEvents();
    """
    return _shell("Delivery Log", "audit", allowed_domain, body, script)
