/* MP Police Sahayak - web client. Plain JavaScript, no external libraries, no inline scripts.
 * All text from the server or the model is escaped before it is placed in the page. */
(() => {
  "use strict";

  // ------------------------------------------------------------------ state
  const S = {
    token: null, user: null, health: null,
    convs: [], convId: null, messages: [], page: "chat",
    streaming: null, drawerMsg: null, docs: [], anaName: null,
    scope: null, scopePrivate: true,   // departments to search: null = all permitted ones
  };
  const $ = (sel, root = document) => root.querySelector(sel);
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const store = {
    get(k) { try { return sessionStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v); } catch { /* storage unavailable */ } },
    pref(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch { return null; } },
  };

  // ------------------------------------------------------------------ API
  async function api(path, { method = "GET", body, raw = false, signal } = {}) {
    const headers = {};
    if (S.token) headers.Authorization = `Bearer ${S.token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal });
    if (res.status === 401 && path !== "/api/auth/login") { signOut(true); throw new Error("Session expired. Sign in again."); }
    if (raw) return res;
    let data = null;
    try { data = await res.json(); } catch { /* empty body */ }
    if (!res.ok) throw new Error((data && data.detail && (typeof data.detail === "string" ? data.detail : "Invalid request")) || `Request failed (${res.status})`);
    return data;
  }

  function toast(msg) {
    const t = $("#toast");
    t.textContent = msg; t.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, 2200);
  }

  function confirmBox(title, text, okLabel = "Delete") {
    return new Promise((resolve) => {
      const d = $("#modal");
      d.innerHTML = `<h3>${esc(title)}</h3><p>${esc(text)}</p><div class="modal-actions">
        <button class="btn" data-v="0">Cancel</button><button class="btn btn-danger" data-v="1">${esc(okLabel)}</button></div>`;
      d.onclick = (e) => { const b = e.target.closest("button[data-v]"); if (b) { d.close(); resolve(b.dataset.v === "1"); } };
      d.oncancel = () => resolve(false);
      d.showModal();
    });
  }

  // ------------------------------------------------------------------ markdown (escape first, then format)
  function inline(raw) {
    let t = esc(raw);
    const codes = [];
    t = t.replace(/`([^`]+)`/g, (m, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
    t = t.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    t = t.replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?!\w)/g, "$1<em>$2</em>");
    t = t.replace(/\[(\d{1,2})\]/g, '<button type="button" class="cite" data-n="$1" aria-label="Open source $1">$1</button>');
    t = t.replace(/\[R\]/g, '<button type="button" class="cite cite-rec" data-r="1" aria-label="Open case records result">R</button>');
    t = t.replace(/\u0000(\d+)\u0000/g, (m, i) => `<code>${codes[+i]}</code>`);
    return t;
  }
  const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
  const cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());

  function blocks(text) {
    const lines = text.split("\n");
    let out = "", para = [], i = 0;
    const flush = () => { if (para.length) { out += `<p>${para.map(inline).join("<br>")}</p>`; para = []; } };
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { flush(); i++; continue; }
      let m;
      if ((m = line.match(/^\s*(#{1,4})\s+(.*)$/))) { flush(); out += `<${m[1].length <= 2 ? "h3" : "h4"}>${inline(m[2])}</${m[1].length <= 2 ? "h3" : "h4"}>`; i++; continue; }
      if (line.trim().startsWith("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        flush();
        const head = cells(line); i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) { rows.push(cells(lines[i])); i++; }
        out += `<div class="tbl"><table><thead><tr>${head.map((c) => `<th>${inline(c)}</th>`).join("")}</tr></thead><tbody>` +
          rows.map((r) => `<tr>${head.map((_, k) => `<td>${inline(r[k] ?? "")}</td>`).join("")}</tr>`).join("") + "</tbody></table></div>";
        continue;
      }
      if (/^\s*([-*•])\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
        flush();
        const ordered = /^\s*\d+[.)]\s+/.test(line);
        const items = [];
        while (i < lines.length && (ordered ? /^\s*\d+[.)]\s+/ : /^\s*([-*•])\s+/).test(lines[i])) {
          items.push(lines[i].replace(ordered ? /^\s*\d+[.)]\s+/ : /^\s*([-*•])\s+/, "")); i++;
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) { items[items.length - 1] += " " + lines[i].trim(); i++; }
        }
        out += `<${ordered ? "ol" : "ul"}>${items.map((it) => `<li>${inline(it)}</li>`).join("")}</${ordered ? "ol" : "ul"}>`;
        continue;
      }
      if (/^\s*>\s?/.test(line)) {
        flush();
        const q = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) { q.push(lines[i].replace(/^\s*>\s?/, "")); i++; }
        out += `<blockquote>${q.map(inline).join("<br>")}</blockquote>`;
        continue;
      }
      para.push(line); i++;
    }
    flush();
    return out;
  }
  function md(src) {
    const parts = String(src || "").split("```");
    return parts.map((p, i) => {
      if (i % 2 === 1) { const nl = p.indexOf("\n"); return `<pre><code>${esc((nl >= 0 ? p.slice(nl + 1) : p).replace(/\n$/, ""))}</code></pre>`; }
      return blocks(p);
    }).join("");
  }

  // ------------------------------------------------------------------ auth
  async function signIn(e) {
    e.preventDefault();
    const btn = $("#login-btn"), err = $("#login-error");
    err.hidden = true; btn.disabled = true; btn.textContent = "Signing in...";
    try {
      const data = await api("/api/auth/login", { method: "POST", body: { username: $("#login-user").value.trim(), password: $("#login-pass").value } });
      S.token = data.token; S.user = data.user;
      store.set("sahayak_token", S.token);
      $("#login-pass").value = "";
      await startApp();
    } catch (ex) {
      err.textContent = ex.message; err.hidden = false;
    } finally { btn.disabled = false; btn.textContent = "Sign in"; }
  }

  async function signOut(expired = false) {
    if (S.streaming) S.streaming.abort();
    if (!expired && S.token) { try { await api("/api/auth/logout", { method: "POST" }); } catch { /* already gone */ } }
    S.token = null; S.user = null; S.convs = []; S.messages = []; S.convId = null;
    store.set("sahayak_token", null);
    $("#app").hidden = true; $("#login").hidden = false;
    if (expired) { $("#login-error").textContent = "Your session ended. Sign in again."; $("#login-error").hidden = false; }
    $("#login-user").focus();
  }

  // ------------------------------------------------------------------ app shell
  const canRead = () => S.user && S.user.can_read_content;
  const scopeText = () => {
    if (!S.user) return "";
    if (!S.user.departments.length) return "No document access";
    return S.user.departments.join(", ") + (S.user.role === "principal" ? " + private" : "");
  };

  // ------------------------------------------------------------------ department picker
  // The officer chooses which of THEIR departments a question searches. The server can only narrow
  // this further (CurrentUser.narrowed); departments without access are shown locked, never searchable.
  const deptName = (d) => ((S.user && S.user.department_names) || {})[d] || d;
  const allDepts = () => Object.keys((S.user && S.user.department_names) || {}).filter((d) => d !== "HQ" || S.user.role === "principal");
  const hasPrivate = () => S.user && S.user.role === "principal";
  const chosen = () => S.scope || (S.user ? S.user.departments : []);
  const isNarrowed = () => S.scope !== null || (hasPrivate() && !S.scopePrivate);
  const scopeKey = () => `sahayak_scope_${S.user ? S.user.username : ""}`;

  function scopeRequest() {
    return { departments: S.scope, include_private: S.scopePrivate };
  }

  function scopeLabel() {
    const mine = S.user.departments, pick = chosen();
    if (!mine.length) return "No document access";
    if (!isNarrowed()) return mine.length === 1 ? `${mine[0]} · ${deptName(mine[0])}` : `All my departments (${mine.length})`;
    if (pick.length === 1 && !(hasPrivate() && S.scopePrivate)) return `Only ${pick[0]} · ${deptName(pick[0])}`;
    return pick.join(", ") + (hasPrivate() && S.scopePrivate ? " + private" : "") || "Private records only";
  }

  function applyScope() {
    if (!S.user) return;
    const btn = $("#scope-btn");
    $("#scope-label").textContent = scopeLabel();
    btn.classList.toggle("narrowed", isNarrowed());
    $("#scope-badge").textContent = `Searching: ${chosen().join(", ") || "private"}${hasPrivate() && S.scopePrivate && chosen().length ? " + private" : ""}`;
    store.set(scopeKey(), JSON.stringify({ scope: S.scope, priv: S.scopePrivate }));
  }

  function setScope(list, priv = S.scopePrivate) {
    const mine = S.user.departments;
    list = list === null ? null : mine.filter((d) => list.includes(d));
    if (list && list.length === mine.length) list = null;              // everything = default
    if (list && !list.length && !(hasPrivate() && priv)) { toast("Keep at least one department"); return; }
    S.scope = list; S.scopePrivate = priv;
    applyScope(); renderScopeMenu();
  }

  function renderScopeMenu() {
    const menu = $("#scope-menu"), mine = S.user.departments, pick = chosen();
    menu.innerHTML = "";
    menu.appendChild(el("h4", "", "Search in"));
    const opt = (cls, on, title, sub, fn, locked = false) => {
      const b = el("button", `scope-opt ${cls}${on ? " on" : ""}`,
        `<span class="box">${locked ? '<span class="i i-lock"></span>' : '<span class="i i-check"></span>'}</span><b>${esc(title)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}`);
      b.type = "button"; b.setAttribute("role", cls === "radio" ? "menuitemradio" : "menuitemcheckbox");
      b.setAttribute("aria-checked", on ? "true" : "false");
      if (locked) { b.disabled = true; b.setAttribute("aria-disabled", "true"); } else b.onclick = fn;
      menu.appendChild(b);
    };
    if (mine.length > 1 || hasPrivate()) {
      opt("radio", !isNarrowed(), "All my departments", mine.map(deptName).join(", ") + (hasPrivate() ? " + my private records" : ""), () => setScope(null, true));
      if (mine.length > 1) opt("radio", isNarrowed() && pick.length === 1, `Only ${mine[0]} · ${deptName(mine[0])}`, "Stay inside one department", () => setScope([mine[0]], false));
      menu.appendChild(el("div", "scope-sep"));
    }
    menu.appendChild(el("h4", "", mine.length > 1 ? "Or pick departments" : "Your department"));
    const only = mine.length === 1 && !hasPrivate();
    for (const d of mine) {
      const on = pick.includes(d);
      if (only) opt("check", true, `${d} · ${deptName(d)}`, "Your department: always searched", () => toast("This is your only department"));
      else opt("check", on, `${d} · ${deptName(d)}`, on ? "Included" : "Not searched",
        () => setScope(on ? pick.filter((x) => x !== d) : [...pick, d]));
    }
    if (hasPrivate()) opt("check", S.scopePrivate, "My private records", "Principal-only notes and HQ files", () => setScope(S.scope === null ? [...mine] : S.scope, !S.scopePrivate));
    const locked = allDepts().filter((d) => !mine.includes(d));
    if (locked.length) {
      menu.appendChild(el("div", "scope-sep"));
      menu.appendChild(el("h4", "", "Other departments"));
      for (const d of locked) opt("check", false, `${d} · ${deptName(d)}`, "No access. An administrator can grant cross-department search.", null, true);
    }
    menu.appendChild(el("div", "scope-foot", "Applies to new questions. Access is still checked by the database for every result."));
  }

  function toggleScopeMenu(force) {
    const menu = $("#scope-menu"), btn = $("#scope-btn");
    const open = force !== undefined ? force : menu.hidden;
    if (open) renderScopeMenu();
    menu.hidden = !open; btn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) { const f = menu.querySelector(".scope-opt:not([disabled])"); if (f) f.focus(); }
  }

  async function startApp() {
    $("#login").hidden = true; $("#app").hidden = false;
    const u = S.user;
    $("#user-name").textContent = u.full_name;
    $("#user-scope").textContent = `${u.username}, ${u.role.replace("_", " ")}`;
    $("#user-avatar").textContent = (u.full_name || u.username).trim().charAt(0).toUpperCase();
    $("#scope-badge").textContent = `Scope: ${scopeText()}`;
    try { const saved = JSON.parse(store.get(scopeKey()) || "null"); if (saved) { S.scope = saved.scope; S.scopePrivate = saved.priv !== false; } } catch { /* ignore */ }
    if (S.scope) { S.scope = S.scope.filter((d) => u.departments.includes(d)); if (!S.scope.length) S.scope = null; }
    applyScope();
    $('.nav-item[data-page="audit"]').hidden = !["admin", "principal"].includes(u.role);
    for (const p of ["chat", "library", "analytics"]) $(`.nav-item[data-page="${p}"]`).hidden = !canRead();
    $("#new-chat").hidden = !canRead(); $(".side-search").hidden = !canRead();
    loadHealth();
    if (canRead()) { await loadConvs(); showPage("chat"); newChat(); }
    else { renderConvs(); showPage("audit"); }
  }

  async function loadHealth() {
    try {
      const h = await api("/api/status");
      S.health = h;
      $("#model-badge").textContent = `${h.llm_model} on this laptop`;
      const db = h.database ? "ok" : "bad", llm = h.ollama && h.ollama.ok ? "ok" : "bad";
      $("#status-line").innerHTML = `<span class="${db}" title="${esc(h.db_location || "")}">Database</span>` +
        `<span class="${llm}">Model</span><span class="${h.storage_mode ? "ok" : ""}" title="${esc(h.storage_location || "")}">Files</span>`;
    } catch { $("#status-line").innerHTML = '<span class="bad">Server unreachable</span>'; }
  }

  function showPage(page) {
    S.page = page;
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
    for (const p of ["chat", "library", "analytics", "audit"]) $(`#view-${p}`).hidden = p !== page;
    const titles = { library: "Library", analytics: "Analytics", audit: "Audit log" };
    if (page !== "chat") $("#top-title").textContent = titles[page];
    else $("#top-title").textContent = currentTitle();
    closeSidebar();
    if (page === "library") loadLibrary();
    if (page === "analytics") loadAnalytics();
    if (page === "audit") loadAudit();
    if (page === "chat") setTimeout(() => $("#input").focus(), 0);
  }
  const currentTitle = () => (S.convs.find((c) => c.conv_id === S.convId) || {}).title || "New chat";
  const openSidebar = () => { $("#app").classList.add("side-open"); $("#scrim").hidden = false; };
  const closeSidebar = () => { $("#app").classList.remove("side-open"); $("#scrim").hidden = true; };

  // ------------------------------------------------------------------ conversations
  async function loadConvs() {
    try { S.convs = (await api("/api/conversations")).conversations; } catch (ex) { toast(ex.message); S.convs = []; }
    renderConvs();
  }

  function groupLabel(iso) {
    const d = new Date(iso), now = new Date();
    const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((day(now) - day(d)) / 86400000);
    if (diff <= 0) return "Today";
    if (diff === 1) return "Yesterday";
    if (diff < 7) return "Previous 7 days";
    if (diff < 30) return "Previous 30 days";
    return "Older";
  }

  function renderConvs() {
    const list = $("#conv-list");
    list.innerHTML = "";
    if (!canRead()) return;
    const q = $("#conv-filter").value.trim().toLowerCase();
    const items = S.convs.filter((c) => !q || c.title.toLowerCase().includes(q));
    if (!items.length) { list.appendChild(el("div", "conv-empty", q ? "No chats match." : "Your chats will appear here.")); return; }
    let last = "";
    for (const c of items) {
      const g = groupLabel(c.updated_at);
      if (g !== last) { list.appendChild(el("div", "conv-group", esc(g))); last = g; }
      const row = el("div", "conv" + (c.conv_id === S.convId ? " active" : ""));
      row.setAttribute("role", "listitem");
      row.innerHTML = `<button class="conv-title" title="${esc(c.title)}">${esc(c.title)}</button>
        <span class="conv-actions"><button aria-label="Rename chat"><span class="i i-edit"></span></button>
        <button aria-label="Delete chat"><span class="i i-trash"></span></button></span>`;
      const [renameBtn, delBtn] = row.querySelectorAll(".conv-actions button");
      row.querySelector(".conv-title").onclick = () => openConv(c.conv_id);
      renameBtn.onclick = () => startRename(row, c);
      delBtn.onclick = () => deleteConv(c);
      list.appendChild(row);
    }
  }

  function startRename(row, c) {
    const input = el("input", "conv-edit");
    input.value = c.title; input.setAttribute("aria-label", "Chat name");
    row.replaceChildren(input); input.focus(); input.select();
    let done = false;
    const finish = async (save) => {
      if (done) return; done = true;
      const title = input.value.trim();
      if (save && title && title !== c.title) {
        try { await api(`/api/conversations/${c.conv_id}`, { method: "PATCH", body: { title } }); c.title = title; }
        catch (ex) { toast(ex.message); }
      }
      renderConvs();
      if (c.conv_id === S.convId && S.page === "chat") $("#top-title").textContent = c.title;
    };
    input.onkeydown = (e) => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); };
    input.onblur = () => finish(true);
  }

  async function deleteConv(c) {
    if (!(await confirmBox("Delete chat?", `"${c.title}" and its answers will be removed. Documents are not affected.`))) return;
    try {
      await api(`/api/conversations/${c.conv_id}`, { method: "DELETE" });
      S.convs = S.convs.filter((x) => x.conv_id !== c.conv_id);
      if (S.convId === c.conv_id) newChat(); else renderConvs();
      toast("Chat deleted");
    } catch (ex) { toast(ex.message); }
  }

  function newChat() {
    if (S.streaming) S.streaming.abort();
    S.convId = null; S.messages = [];
    if (S.page !== "chat") showPage("chat");
    $("#top-title").textContent = "New chat";
    renderConvs(); renderThread(); closeDrawer(); closeSidebar();
    $("#input").focus();
  }

  async function openConv(id) {
    if (S.streaming) S.streaming.abort();
    S.convId = id; if (S.page !== "chat") showPage("chat");
    renderConvs(); closeDrawer(); closeSidebar();
    $("#top-title").textContent = currentTitle();
    $("#thread").innerHTML = '<div class="msg"><div class="ai-status"><span class="dots"><i></i><i></i><i></i></span>Loading chat</div></div>';
    try {
      const data = await api(`/api/conversations/${id}`);
      S.messages = data.messages.map((m) => ({ ...m, citations: m.citations || [], evidence: m.evidence || [],
        warnings: m.warnings || [], records: (m.stats && m.stats.records) || null, scope: (m.stats && m.stats.scope) || null }));
    } catch (ex) { S.messages = []; toast(ex.message); }
    renderThread(true);
  }

  // ------------------------------------------------------------------ thread rendering
  function suggestions() {
    const d = (S.user && S.user.departments) || [];
    const s = [];
    if (d.includes("D01")) s.push(["FIR 145/2025 mein aaropi kaun hai aur kya recover hua?", "Hinglish"],
      ["एफआईआर 233/2025 में कौन सा वाहन चोरी हुआ?", "हिंदी"]);
    if (d.includes("D02")) s.push(["Ujjain ke fake KYC call ki details bhejo jo pichhle 2 mahine mein aaye", "Hinglish, period filter"],
      ["UPI fraud ke kitne cases hain aur kis district mein sabse zyada?", "Hinglish, exact counts"]);
    if (d.includes("D03")) s.push(["Show stolen car reports from July 2025", "English, finds 'taken from parking'"],
      ["Katni Road par kitne accidents hue?", "Hinglish"]);
    if (S.user && S.user.role === "principal") s.unshift(["Tell me about Rahul Sharma", "Keeps same-name persons apart"]);
    s.splice(1, 0, ["Mere department ke sabhi cases dikhao", "Full list from case records"]);
    s.push(["How many cases are there in my scope, by district?", "Exact counts, not a guess"]);
    s.push(["Kaun se cases abhi pending hain?", "Hinglish, filtered list"]);
    return s.slice(0, 4);
  }

  function renderThread(scrollEnd = false) {
    const t = $("#thread");
    t.innerHTML = "";
    if (!canRead()) {
      t.appendChild(el("div", "admin-note", "<p>Your role manages the platform but cannot read document content. Use the audit log to review activity.</p>"));
      return;
    }
    if (!S.messages.length) {
      const first = (S.user.full_name || "").split(",")[0];
      const w = el("div", "welcome");
      w.innerHTML = `<h1>Namaste${first ? ", " + esc(first) : ""}</h1>
        <p>Ask about the records you are allowed to see. Every answer shows its sources, and you can open the original file.</p>
        <div class="suggest"></div>`;
      const box = w.querySelector(".suggest");
      for (const [q, hint] of suggestions()) {
        const b = el("button", null, `${esc(q)}<small>${esc(hint)}</small>`);
        b.onclick = () => send(q);
        box.appendChild(b);
      }
      t.appendChild(w);
      return;
    }
    S.messages.forEach((m, idx) => t.appendChild(renderMsg(m, idx)));
    if (scrollEnd) t.scrollTop = t.scrollHeight;
  }

  function renderMsg(m, idx) {
    if (m.role === "user") {
      const w = el("div", "msg msg-user");
      w.appendChild(el("div", "bubble", esc(m.content)));
      return w;
    }
    const w = el("div", "msg msg-ai");
    w.dataset.idx = idx;
    w.innerHTML = '<div class="ai-mark" aria-hidden="true"></div><div class="ai-body"></div>';
    fillAi(w.querySelector(".ai-body"), m, idx);
    return w;
  }

  function fillAi(body, m, idx) {
    body.innerHTML = "";
    if (m.pending && !m.content) {
      body.appendChild(el("div", "ai-status", `<span class="dots"><i></i><i></i><i></i></span>${esc(m.status || "Thinking")}`));
    }
    if (m.content) {
      const c = el("div", "md" + (m.pending ? " caret" : ""), md(m.content));
      body.appendChild(c);
    }
    if (m.error) body.appendChild(el("div", "note note-error", `<span class="i i-warn"></span><span>${esc(m.error)}</span>`));
    if (!m.pending) {
      for (const w of m.warnings || []) body.appendChild(el("div", "note", `<span class="i i-warn"></span><span>${esc(w)}</span>`));
      if (m.records) {
        const row = el("div", "sources");
        const chip = el("button", "src-chip", `<span class="cite cite-rec">R</span><span class="src-name">Case records search</span><span class="src-loc">${esc(m.records.total.toLocaleString())} rows</span>`);
        chip.onclick = () => openRecords(m);
        const dl = el("button", "src-more", "Download full list (CSV)");
        dl.onclick = () => exportRecords(m.records);
        row.append(chip, dl);
        body.appendChild(row);
      }
      const docs = (m.citations || []).filter((c) => typeof c.n === "number");
      if (docs.length || (m.evidence || []).length) {
        const row = el("div", "sources");
        docs.slice(0, 4).forEach((c) => {
          const b = el("button", "src-chip", `<span class="cite">${esc(c.n)}</span><span class="src-name">${esc(c.filename)}</span><span class="src-loc">${esc(c.location)}</span>`);
          b.title = `${c.filename}, ${c.location}`;
          b.onclick = () => openDrawer(m, c.n);
          row.appendChild(b);
        });
        const more = (m.evidence || []).length;
        const b = el("button", "src-more", docs.length ? `All ${more} sources` : `${more} source${more === 1 ? "" : "s"} checked`);
        b.onclick = () => openDrawer(m, null);
        if (more) row.appendChild(b);
        body.appendChild(row);
      }
      if (m.content) body.appendChild(actionsBar(m, idx));
    }
    body.querySelectorAll("button.cite").forEach((b) => { b.onclick = () => (b.dataset.r ? openRecords(m) : openDrawer(m, +b.dataset.n)); });
  }

  function actionsBar(m, idx) {
    const bar = el("div", "actions");
    const isLast = idx === S.messages.length - 1;
    const add = (icon, label, fn, on = false) => {
      const b = el("button", on ? "on" : "", `<span class="i ${icon}"></span>`);
      b.setAttribute("aria-label", label); b.title = label; b.onclick = fn; bar.appendChild(b); return b;
    };
    add("i-copy", "Copy answer", async () => {
      try { await navigator.clipboard.writeText(m.content.replace(/\[(\d{1,2}|DB)\]/g, "")); toast("Copied"); }
      catch { toast("Copy is not available in this browser"); }
    });
    if (isLast && m.msg_id) add("i-redo", "Regenerate answer", () => regenerate());
    if (m.msg_id) {
      add("i-up", "Good answer", () => feedback(m, 1), m.feedback === 1);
      add("i-down", "Bad answer", () => feedback(m, -1), m.feedback === -1);
      add("i-doc", "Export as Word report", () => exportReport(m));
    }
    const st = m.stats || {}, llm = m.llm || st.llm, timing = m.timing || st.timing;
    const bits = [];
    if (m.language) bits.push({ en: "English", hi: "Hindi", hinglish: "Hinglish" }[m.language] || m.language);
    if (m.records) bits.push("exact database search");
    if (timing && timing.total_seconds) bits.push(`${timing.total_seconds} s`);
    if (llm && llm.tokens_per_second) bits.push(`${llm.tokens_per_second} tokens/s`);
    if (bits.length) bar.appendChild(el("span", "meta", esc(bits.join(", "))));
    if (m.scope && S.user && S.user.departments.length > 1)
      bar.appendChild(el("span", "answer-scope", `<span class="i i-layers"></span>Searched ${esc(m.scope.join(", ") || "private records")}`));
    return bar;
  }

  async function feedback(m, rating) {
    const value = m.feedback === rating ? 0 : rating;
    try {
      await api(`/api/messages/${m.msg_id}/feedback`, { method: "POST", body: { rating: value } });
      m.feedback = value || null; rerenderMsg(m); toast(value ? "Thanks for the feedback" : "Feedback removed");
    } catch (ex) { toast(ex.message); }
  }

  async function exportReport(m) {
    try {
      const res = await api(`/api/messages/${m.msg_id}/report`, { raw: true });
      if (!res.ok) throw new Error("Could not create the report");
      const name = (res.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/);
      downloadBlob(await res.blob(), name ? name[1] : "report.docx");
      toast("Report downloaded");
    } catch (ex) { toast(ex.message); }
  }

  function rerenderMsg(m) {
    const idx = S.messages.indexOf(m);
    const node = $(`#thread .msg-ai[data-idx="${idx}"] .ai-body`);
    if (node) fillAi(node, m, idx);
  }

  // ------------------------------------------------------------------ sending + streaming
  const nearBottom = () => { const t = $("#thread"); return t.scrollHeight - t.scrollTop - t.clientHeight < 140; };
  const toBottom = () => { const t = $("#thread"); t.scrollTop = t.scrollHeight; };

  function setStreaming(on) {
    const b = $("#send-btn");
    b.classList.toggle("stop", on);
    b.setAttribute("aria-label", on ? "Stop generating" : "Send message");
    b.disabled = !on && !$("#input").value.trim();
  }

  async function send(text, regen = false) {
    text = (text || "").trim();
    if (!text || S.streaming || !canRead()) return;
    if (!regen) S.messages.push({ role: "user", content: text });
    const a = { role: "assistant", content: "", pending: true, status: "Understanding your question", citations: [], evidence: [], warnings: [],
      scopeReq: scopeRequest(), scope: chosen().slice() };
    S.messages.push(a);
    renderThread(); toBottom();
    const node = () => $(`#thread .msg-ai[data-idx="${S.messages.indexOf(a)}"] .ai-body`);
    const ctrl = new AbortController(); S.streaming = ctrl; setStreaming(true);
    let raf = 0, aborted = false;
    const paint = () => { raf = 0; const stick = nearBottom(); const n = node(); if (n) fillAi(n, a, S.messages.indexOf(a)); if (stick) toBottom(); };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(paint); };
    try {
      const res = await api("/api/chat/stream", { method: "POST", raw: true, signal: ctrl.signal,
        body: { message: text, conversation_id: S.convId, regenerate: regen, ...a.scopeReq } });
      if (!res.ok) { let d = null; try { d = await res.json(); } catch { /* none */ } throw new Error((d && d.detail) || `Request failed (${res.status})`); }
      const reader = res.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let cut;
        while ((cut = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, cut); buf = buf.slice(cut + 2);
          let ev = "message", data = "";
          for (const line of chunk.split("\n")) {
            if (line.startsWith("event:")) ev = line.slice(6).trim();
            else if (line.startsWith("data:")) data += line.slice(5).trim();
          }
          if (!data) continue;
          handleEvent(a, ev, JSON.parse(data));
          schedule();
        }
      }
    } catch (ex) {
      if (ex.name === "AbortError") { aborted = true; a.warnings = [...(a.warnings || []), "Stopped before the answer was complete."]; }
      else a.error = ex.message;
    } finally {
      a.pending = false; S.streaming = null; setStreaming(false);
      if (raf) cancelAnimationFrame(raf);
      if (!a.content && !a.error && !(a.warnings || []).length) a.error = "No answer was received.";
      paint();
      await loadConvs();
      if (S.page === "chat") $("#top-title").textContent = currentTitle();
      // a stopped answer is saved by the server; reload so it gets its id and actions
      if (aborted && S.convId) { const id = S.convId; setTimeout(() => { if (S.convId === id && !S.streaming) openConv(id); }, 1200); }
    }
  }

  function handleEvent(a, ev, d) {
    if (ev === "meta") {
      if (!S.convId) { S.convId = d.conversation_id; }
      a.language = d.language;
      $("#top-title").textContent = d.title || "New chat";
    } else if (ev === "sources") {
      a.evidence = d.evidence || [];
      a.records = d.records || null;
      if (a.records) a.records._scope = a.scopeReq;
      const n = a.evidence.length;
      a.status = a.records ? `Counted ${a.records.total.toLocaleString()} matching case records`
        : n ? `Found ${n} relevant source${n === 1 ? "" : "s"}. Writing the answer` : "No matching documents found";
    } else if (ev === "status") {
      a.status = d.text || a.status;
    } else if (ev === "token") {
      a.content += d.t;
    } else if (ev === "done") {
      Object.assign(a, { content: d.answer || a.content, citations: d.citations || [], warnings: d.warnings || [],
        msg_id: d.msg_id, llm: d.llm, timing: d.timing, language: d.language, records: d.records || a.records });
      if (a.records) a.records._scope = a.scopeReq;
    } else if (ev === "error") {
      a.error = d.message;
    }
  }

  function regenerate() {
    const last = S.messages[S.messages.length - 1];
    const prevUser = [...S.messages].reverse().find((m) => m.role === "user");
    if (!last || last.role !== "assistant" || !prevUser) return;
    S.messages.pop();
    send(prevUser.content, true);
  }

  // ------------------------------------------------------------------ sources drawer
  function openDrawer(m, n) {
    S.drawerMsg = m;
    const body = $("#drawer-body");
    const cited = new Set((m.citations || []).map((c) => String(c.n)));
    const ev = m.evidence || [];
    $("#drawer-title").textContent = n ? `Source ${n}` : "Sources";
    body.innerHTML = "";
    const db = (m.citations || []).find((c) => c.n === "DB");
    body.appendChild(el("p", "drawer-sub", ev.length
      ? `The answer was written from these ${ev.length} passage${ev.length === 1 ? "" : "s"}, all inside your permitted scope.`
        + (db ? " Numbers marked DB come from an exact database count." : "")
      : "No document passages were used for this answer."));
    const usedList = ev.filter((e) => cited.has(String(e.n)));
    const otherList = ev.filter((e) => !cited.has(String(e.n)));
    const section = (title, list) => {
      if (!list.length) return;
      if (title) body.appendChild(el("div", "drawer-section", esc(title)));
      list.forEach((e) => body.appendChild(caseCard(e, n && +n === e.n)));
    };
    section(usedList.length ? "Cited in the answer" : "", usedList);
    section(usedList.length ? "Also checked" : "Checked", otherList);
    $("#drawer").classList.add("open"); $("#drawer").setAttribute("aria-hidden", "false");
    const hl = body.querySelector(".case.hl");
    if (hl) hl.scrollIntoView({ block: "center" });
    $("#drawer-close").focus();
  }

  function caseCard(e, highlight) {
    const c = el("div", "case" + (highlight ? " hl" : ""));
    const how = (e.matched_by || []).length ? `, matched by ${e.matched_by.join(" + ")}` : "";
    c.innerHTML = `<div class="case-head"><span class="cite">${esc(e.n)}</span><div>
        <div class="case-name">${esc(e.filename)}</div>
        <div class="case-where">${esc(e.location)}, department ${esc(e.department_id)}${esc(how)}</div></div></div>
      <div class="case-snip">${esc(e.snippet || "")}</div>
      <div class="case-foot"><button class="btn" data-a="open"><span class="i i-open"></span>Open file</button>
        <button class="btn" data-a="dl"><span class="i i-download"></span>Download</button></div>`;
    c.querySelector('[data-a="open"]').onclick = () => openFile(e.doc_id, e.filename, false);
    c.querySelector('[data-a="dl"]').onclick = () => openFile(e.doc_id, e.filename, true);
    return c;
  }

  function openRecords(m) {
    const r = m.records;
    if (!r) return;
    const body = $("#drawer-body");
    $("#drawer-title").textContent = "Case records";
    body.innerHTML = "";
    body.appendChild(el("p", "drawer-sub",
      `Exact result from the structured case records (approved database rows and Excel/CSV registers) inside your scope. `
      + `The model did not count anything.`));
    const head = el("div", "rec-total", `<strong>${esc(r.total.toLocaleString())}</strong> matching records`);
    body.appendChild(head);
    body.appendChild(el("div", "rec-filters", `Filters: ${esc(r.filters_text || "all records in scope")}`));
    const dl = el("button", "btn btn-primary rec-dl", '<span class="i i-download"></span>Download full list (CSV)');
    dl.onclick = () => exportRecords(r);
    body.appendChild(dl);
    const names = { district: "By district", offence: "By offence", status: "By status", year: "By year" };
    for (const [key, title] of Object.entries(names)) {
      const rows = (r.breakdown || {})[key] || [];
      if (!rows.length) continue;
      body.appendChild(el("div", "drawer-section", esc(title)));
      const max = Math.max(1, ...rows.map((x) => x.cases));
      const box = el("div", "rec-bars");
      rows.forEach((x) => {
        const line = el("div", "rec-bar", `<span class="rec-label" title="${esc(x.label)}">${esc(x.label)}</span>
          <span class="bar-track"><span class="bar-fill"></span></span><span class="bar-value">${esc(x.cases.toLocaleString())}</span>`);
        box.appendChild(line);
        requestAnimationFrame(() => { line.querySelector(".bar-fill").style.width = `${(x.cases / max) * 100}%`; });
      });
      body.appendChild(box);
    }
    $("#drawer").classList.add("open"); $("#drawer").setAttribute("aria-hidden", "false");
    $("#drawer-close").focus();
  }

  async function exportRecords(r) {
    try {
      const res = await api("/api/records/export", { method: "POST", raw: true,
        body: { filters: r.filters || {}, ...(r._scope || {}) } });
      if (!res.ok) throw new Error("Could not export the records");
      const name = (res.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/);
      downloadBlob(await res.blob(), name ? name[1] : "case_records.csv");
      toast(`Downloaded ${r.total.toLocaleString()} records`);
    } catch (ex) { toast(ex.message); }
  }

  function closeDrawer() { $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true"); }

  async function openFile(docId, filename, download) {
    if (!docId) return;
    const win = download ? null : window.open("", "_blank");
    try {
      const res = await api(`/api/documents/${docId}/file`, { raw: true });
      if (!res.ok) throw new Error(res.status === 404 ? "You do not have access to this file, or it no longer exists." : "Could not open the file");
      const blob = await res.blob();
      const previewable = /^(application\/pdf|image\/|text\/plain)/.test(blob.type);
      if (download || !previewable) { if (win) win.close(); downloadBlob(blob, filename); return; }
      const url = URL.createObjectURL(blob);
      if (win) win.location = url; else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (ex) { if (win) win.close(); toast(ex.message); }
  }

  function downloadBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = el("a"); a.href = url; a.download = name || "file"; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  // ------------------------------------------------------------------ library
  async function loadLibrary() {
    const table = $("#lib-table");
    table.innerHTML = "<tbody><tr><td>Loading documents...</td></tr></tbody>";
    try { S.docs = (await api("/api/documents")).documents; } catch (ex) { table.innerHTML = `<tbody><tr><td>${esc(ex.message)}</td></tr></tbody>`; return; }
    const fill = (sel, values, label) => {
      const s = $(sel), cur = s.value;
      s.innerHTML = `<option value="">${label}</option>` + [...new Set(values)].sort().map((v) => `<option>${esc(v)}</option>`).join("");
      s.value = cur;
    };
    fill("#lib-dept", S.docs.map((d) => d.department_id), "All departments");
    fill("#lib-type", S.docs.map((d) => d.file_type), "All types");
    renderLibrary();
  }

  function renderLibrary() {
    const q = $("#lib-filter").value.trim().toLowerCase(), dept = $("#lib-dept").value, type = $("#lib-type").value;
    const rows = S.docs.filter((d) => (!q || `${d.filename} ${d.title || ""}`.toLowerCase().includes(q))
      && (!dept || d.department_id === dept) && (!type || d.file_type === type));
    $("#lib-sub").textContent = `${S.docs.length} documents you can open. Select a row to view the original file.`;
    const shown = rows.slice(0, 500);
    $("#lib-table").innerHTML = `<thead><tr><th>Document</th><th>Department</th><th>Access</th><th>Type</th><th>Chunks</th><th>Added</th></tr></thead><tbody>` +
      shown.map((d) => `<tr class="click" data-id="${esc(d.doc_id)}" data-name="${esc(d.filename)}" tabindex="0">
        <td><div>${esc(d.title || d.filename)}</div><div class="case-where">${esc(d.filename)}</div></td>
        <td>${esc(d.department_id)}</td><td><span class="tag ${d.visibility === "private" ? "tag-private" : ""}">${d.visibility === "private" ? "Private" : "Department"}</span></td>
        <td>${esc((d.file_type || "").toUpperCase())}</td><td>${esc(d.chunk_count)}</td>
        <td>${esc(new Date(d.ingested_at).toLocaleDateString())}</td></tr>`).join("") + "</tbody>";
    $("#lib-foot").textContent = rows.length > shown.length ? `Showing 500 of ${rows.length}. Use the filter to narrow down.` : `${rows.length} shown.`;
    $("#lib-table").querySelectorAll("tr.click").forEach((tr) => {
      const go = () => openFile(+tr.dataset.id, tr.dataset.name, false);
      tr.onclick = go; tr.onkeydown = (e) => { if (e.key === "Enter") go(); };
    });
  }

  // ------------------------------------------------------------------ analytics
  async function loadAnalytics() {
    const tabs = $("#ana-tabs");
    if (!tabs.children.length) {
      const list = await api("/api/analytics");
      for (const [name, title] of Object.entries(list)) {
        const b = el("button", null, esc(title.replace("Cases by ", "By ")));
        b.setAttribute("role", "tab"); b.dataset.name = name;
        b.onclick = () => runAnalytics(name);
        tabs.appendChild(b);
      }
    }
    runAnalytics(S.anaName || "cases_by_district");
  }

  async function runAnalytics(name, explain = false) {
    S.anaName = name;
    document.querySelectorAll("#ana-tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.name === name)));
    if (!explain) $("#ana-text").hidden = true;
    try {
      const d = await api(`/api/analytics/${name}${explain ? "?explain=true" : ""}`);
      $("#ana-total").innerHTML = `<strong>${esc(d.total_cases)}</strong>cases in your scope (${esc(d.scope.join(", "))})`;
      const key = d.rows.length ? Object.keys(d.rows[0]).find((k) => k !== "cases") : "";
      const max = Math.max(1, ...d.rows.map((r) => r.cases));
      const bars = $("#ana-bars");
      bars.innerHTML = "";
      d.rows.forEach((r) => {
        const row = el("div", "bar", `<span class="bar-label" title="${esc(r[key])}">${esc(r[key])}</span>
          <span class="bar-track"><span class="bar-fill"></span></span><span class="bar-value">${esc(r.cases)}</span>`);
        bars.appendChild(row);
        requestAnimationFrame(() => { row.querySelector(".bar-fill").style.width = `${(r.cases / max) * 100}%`; });
      });
      if (explain) { const t = $("#ana-text"); t.innerHTML = md(d.explanation || ""); t.hidden = false; }
    } catch (ex) { toast(ex.message); }
  }

  // ------------------------------------------------------------------ audit
  async function loadAudit() {
    const table = $("#audit-table");
    table.innerHTML = "<tbody><tr><td>Loading...</td></tr></tbody>";
    try {
      const rows = (await api("/api/audit?limit=200")).rows;
      const summary = (d) => {
        if (!d) return "";
        const parts = [];
        if (d.question) parts.push(`"${d.question}"`);
        if (d.query) parts.push(`"${d.query}"`);
        if (d.filename) parts.push(d.filename);
        if (d.evidence_doc_ids) parts.push(`${d.evidence_doc_ids.length} docs used`);
        if (d.name) parts.push(d.name);
        if (d.report_id) parts.push(d.report_id);
        return parts.join(", ") || JSON.stringify(d).slice(0, 140);
      };
      table.innerHTML = "<thead><tr><th>Time</th><th>User</th><th>Action</th><th>Details</th></tr></thead><tbody>" +
        rows.map((r) => `<tr><td>${esc(new Date(r.ts).toLocaleString())}</td><td>${esc(r.username || "-")}</td>
          <td><span class="tag">${esc(r.action)}</span></td><td>${esc(summary(r.detail))}</td></tr>`).join("") + "</tbody>";
    } catch (ex) { table.innerHTML = `<tbody><tr><td>${esc(ex.message)}</td></tr></tbody>`; }
  }

  // ------------------------------------------------------------------ theme
  function applyTheme(t) { document.documentElement.dataset.theme = t; store.pref("sahayak_theme", t); }

  // ------------------------------------------------------------------ wiring
  function wire() {
    $("#login-form").addEventListener("submit", signIn);
    $("#logout-btn").onclick = () => signOut(false);
    $("#theme-btn").onclick = () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
    $("#new-chat").onclick = newChat;
    document.querySelectorAll(".nav-item").forEach((b) => { b.onclick = () => showPage(b.dataset.page); });
    $("#conv-filter").oninput = renderConvs;
    $("#open-sidebar").onclick = openSidebar; $("#close-sidebar").onclick = closeSidebar; $("#scrim").onclick = closeSidebar;
    $("#drawer-close").onclick = closeDrawer;
    $("#scope-btn").onclick = (e) => { e.stopPropagation(); toggleScopeMenu(); };
    $("#scope-badge").onclick = (e) => { e.stopPropagation(); if (S.page !== "chat") showPage("chat"); toggleScopeMenu(true); };
    $("#scope-menu").onclick = (e) => e.stopPropagation();
    document.addEventListener("click", () => { if (!$("#scope-menu").hidden) toggleScopeMenu(false); });
    const side = (collapsed) => { $("#app").classList.toggle("side-collapsed", collapsed); store.pref("sahayak_side", collapsed ? "1" : "0"); };
    side(store.pref("sahayak_side") === "1");
    $("#toggle-side").onclick = () => side(!$("#app").classList.contains("side-collapsed"));
    const thread = $("#thread"), jump = $("#jump-btn");
    thread.addEventListener("scroll", () => { jump.hidden = nearBottom(); }, { passive: true });
    jump.onclick = () => { toBottom(); jump.hidden = true; };
    $("#lib-filter").oninput = renderLibrary; $("#lib-dept").onchange = renderLibrary; $("#lib-type").onchange = renderLibrary;
    $("#ana-explain").onclick = () => { $("#ana-text").hidden = false; $("#ana-text").textContent = "The local model is reading the numbers..."; runAnalytics(S.anaName, true); };

    const input = $("#input");
    const placeholder = () => { input.placeholder = window.innerWidth < 600 ? "Ask in English, हिंदी or Hinglish" : "Ask about your records in English, हिंदी or Hinglish"; };
    placeholder(); window.addEventListener("resize", placeholder);
    const grow = () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 200) + "px"; };
    input.addEventListener("input", () => { grow(); if (!S.streaming) $("#send-btn").disabled = !input.value.trim(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#composer").requestSubmit(); }
    });
    $("#composer").addEventListener("submit", (e) => {
      e.preventDefault();
      if (S.streaming) { S.streaming.abort(); return; }
      const text = input.value;
      if (!text.trim()) return;
      input.value = ""; grow(); $("#send-btn").disabled = true;
      send(text);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { closeDrawer(); closeSidebar(); if (!$("#scope-menu").hidden) { toggleScopeMenu(false); $("#scope-btn").focus(); } }
      if ((e.ctrlKey || e.metaKey) && (e.key === "b" || e.key === "B") && window.innerWidth > 900) { e.preventDefault(); $("#toggle-side").click(); }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "o" || e.key === "O") && canRead()) { e.preventDefault(); newChat(); }
      if (e.altKey && (e.key === "n" || e.key === "N") && canRead()) { e.preventDefault(); newChat(); }
    });
  }

  async function boot() {
    applyTheme(store.pref("sahayak_theme") || "dark");
    wire();
    const saved = store.get("sahayak_token");
    if (saved) {
      S.token = saved;
      try { S.user = await api("/api/me"); await startApp(); return; } catch { S.token = null; store.set("sahayak_token", null); }
    }
    $("#login").hidden = false; $("#login-user").focus();
  }

  boot();
})();
