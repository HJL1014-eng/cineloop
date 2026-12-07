/* CineLoop 影聚 前端（原生 JavaScript，無需建置工具） */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const view = $("#view");

const state = { me: null, platforms: [] };
const STATUS = { want: "準備開追", watching: "追劇中", done: "已完食" };
const EMOJI = { hype: "🔥 狂推", avoid: "💣 避雷", cry: "😭 哭爆" };

/* ---------------- 工具 ---------------- */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    let msg = data?.detail ?? "發生錯誤";
    if (Array.isArray(msg)) msg = "輸入格式不正確：" + msg.map((d) => d.loc?.slice(-1)[0]).join("、");
    const err = new Error(msg);
    err.status = res.status;
    throw err;
  }
  return data;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), 2400);
}
function posterBg(hue) {
  return `background: linear-gradient(150deg, hsl(${hue} 85% 62%), hsl(${(hue + 35) % 360} 75% 40%));`;
}
function timeAgo(iso) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "剛剛";
  if (s < 3600) return Math.floor(s / 60) + " 分鐘前";
  if (s < 86400) return Math.floor(s / 3600) + " 小時前";
  return Math.floor(s / 86400) + " 天前";
}
function needLogin() {
  if (state.me) return false;
  openAuth();
  return true;
}

/* ---------------- 共用元件 ---------------- */
function platBadge(a) {
  if (a.state === "cinema") return `<span class="plat cinema">🎬 院線上映</span>`;
  const label = a.state === "included" ? "✓ 已訂閱" : a.state === "cinema" ? "院線上映" : a.state === "rent" ? `租借 $${a.price}` : "需訂閱";
  return `<span class="plat ${a.state}" title="${esc(a.name)}">${esc(a.name)}・${label}</span>`;
}
function leavingNote(t) {
  const soon = t.availability.filter((a) => a.days_left !== null && a.days_left <= 14);
  if (!soon.length) return "";
  const a = soon.sort((x, y) => x.days_left - y.days_left)[0];
  return `<div class="leaving">⏳ ${esc(a.name)} 剩 ${a.days_left} 天下架</div>`;
}
function card(t) {
  return `
  <article class="card" data-title="${t.id}">
    <div class="poster" style="${posterBg(t.hue)}">
      <span class="kind">${esc(t.kind)} · ${t.year}</span>
      ${t.my_status ? `<span class="mystatus">${STATUS[t.my_status]}</span>` : ""}
      ${esc(t.title)}
    </div>
    <div class="card-body">
      <div class="card-meta">${releasedLabel(t)}${esc(t.genres.replaceAll(",", " / "))}</div>
      <div class="plats">${t.availability.map(platBadge).join("")}</div>
      ${leavingNote(t)}
      <div class="tags">${t.tags.map((g) => `<span class="tag" data-tag="${esc(g)}">#${esc(g)}</span>`).join("")}</div>
    </div>
  </article>`;
}
function releasedLabel(t) {
  if (!t.released) return "";
  const isCinema = t.availability.some((a) => a.state === "cinema");
  return `${t.released.slice(5).replace("-", "/")} ${isCinema ? "上映" : "上線"} · `;
}
function grid(titles, empty = "找不到符合的作品") {
  return titles.length ? `<div class="grid">${titles.map(card).join("")}</div>` : `<div class="empty">${empty}</div>`;
}
function post(a) {
  const head = a.kind === "review"
    ? `寫了短評 <span class="post-title" data-title="${a.title_id}">《${esc(a.title)}》</span>`
    : `把 <span class="post-title" data-title="${a.title_id}">《${esc(a.title)}》</span> 標為<span class="status-pill ${a.status}">${esc(a.status_label)}</span>`;
  const body = a.kind === "review"
    ? (a.spoiler
        ? `<div class="review-body spoiler"><span class="spoiler-text">${esc(a.body)}</span></div>`
        : `<div class="review-body">${esc(a.body)}</div>`)
    : "";
  return `
  <div class="post">
    <span class="avatar">${esc(a.avatar)}</span>
    <div class="post-main">
      <div class="post-head"><b>${esc(a.display_name)}</b>${head}</div>
      ${body}
      <div class="row">
        <div class="reacts">
          ${Object.entries(EMOJI).map(([k, label]) =>
            `<button class="react ${a.my_reaction === k ? "on" : ""}" data-react="${a.id}" data-emoji="${k}">${label} ${a.reactions[k] || ""}</button>`).join("")}
        </div>
        <span class="spacer"></span><span class="time">${timeAgo(a.created_at)}</span>
      </div>
    </div>
  </div>`;
}

/* ---------------- 全域事件（事件委派） ---------------- */
document.addEventListener("click", async (e) => {
  const el = e.target;
  if (el.closest("[data-close]")) return closeModal();
  const spoil = el.closest(".spoiler");
  if (spoil) return spoil.classList.add("revealed");
  const tag = el.closest("[data-tag]");
  if (tag && !el.closest(".filters")) {
    e.stopPropagation();
    closeModal();
    location.hash = "#/search?tag=" + encodeURIComponent(tag.dataset.tag);
    return;
  }
  const react = el.closest("[data-react]");
  if (react) {
    if (needLogin()) return;
    await api(`/api/activities/${react.dataset.react}/react`, { method: "POST", body: { emoji: react.dataset.emoji } });
    return route();
  }
  const titleEl = el.closest("[data-title]");
  if (titleEl) return openTitle(titleEl.dataset.title);
});

/* ---------------- Modal ---------------- */
function openModal(html, narrow = false) {
  $("#modal-body").innerHTML = html;
  $(".modal-box").classList.toggle("narrow", narrow);
  $("#modal").hidden = false;
  document.body.style.overflow = "hidden";
}
function closeModal() {
  $("#modal").hidden = true;
  document.body.style.overflow = "";
}
document.addEventListener("keydown", (e) => e.key === "Escape" && closeModal());

/* ---------------- 登入／註冊 ---------------- */
function openAuth(mode = "login") {
  const isLogin = mode === "login";
  openModal(`
    <h2>${isLogin ? "登入 CineLoop" : "建立帳號"}</h2>
    <p class="muted small">${isLogin ? "示範帳號：alice／bob／carol，密碼 demo1234" : "帳號限英數字與底線，密碼至少 8 碼"}</p>
    <form id="auth-form">
      ${isLogin ? "" : `<label class="field">暱稱<input class="input" name="display_name" required maxlength="30"></label>`}
      <label class="field">帳號<input class="input" name="username" required autocomplete="username"></label>
      <label class="field">密碼<input class="input" name="password" type="password" required autocomplete="${isLogin ? "current-password" : "new-password"}"></label>
      <p id="auth-err" class="small" style="color:var(--danger)"></p>
      <button class="btn primary" style="width:100%">${isLogin ? "登入" : "註冊並登入"}</button>
    </form>
    <p class="small muted" style="text-align:center;margin-top:14px">
      ${isLogin ? `還沒有帳號？<a href="#" id="auth-switch" style="color:var(--accent)">免費註冊</a>`
                : `已經有帳號？<a href="#" id="auth-switch" style="color:var(--accent)">登入</a>`}
    </p>`, true);
  $("#auth-switch").onclick = (e) => { e.preventDefault(); openAuth(isLogin ? "register" : "login"); };
  $("#auth-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    try {
      await api(isLogin ? "/api/login" : "/api/register", { method: "POST", body });
      closeModal();
      await loadMe();
      toast(isLogin ? "歡迎回來！" : "註冊成功，先去「我的」設定你訂閱的平台吧");
      route();
    } catch (err) {
      $("#auth-err").textContent = err.message;
    }
  };
}
async function loadMe() {
  state.me = (await api("/api/me")).user;
  const box = $("#userbox");
  if (state.me) {
    box.innerHTML = `
      <span class="avatar">${esc(state.me.avatar)}</span>
      <span class="uname">${esc(state.me.display_name)}</span>
      ${state.me.plan === "pro" ? `<span class="pro-badge">PRO</span>` : ""}
      <button class="btn sm ghost" id="logout">登出</button>`;
    $("#logout").onclick = async () => { await api("/api/logout", { method: "POST" }); await loadMe(); location.hash = "#/"; route(); };
  } else {
    box.innerHTML = `<button class="btn sm primary" id="login-btn">登入／註冊</button>`;
    $("#login-btn").onclick = () => openAuth();
  }
}

/* ---------------- 作品詳細 ---------------- */
async function openTitle(id) {
  const t = await api(`/api/titles/${id}`);
  openModal(`
  <div class="detail">
    <div><div class="poster" style="${posterBg(t.hue)}"><span class="kind">${esc(t.kind)} · ${t.year}</span>${esc(t.title)}</div></div>
    <div>
      <h2 style="font-size:1.6rem">${esc(t.title)}</h2>
      ${t.original && t.original !== t.title ? `<div class="muted small" style="margin:-6px 0 6px">${esc(t.original)}</div>` : ""}
      <div class="muted small">${esc(t.genres.replaceAll(",", " / "))} · 導演 ${esc(t.director.replaceAll(",", "、"))} · 主演 ${esc(t.cast_list.replaceAll(",", "、"))}</div>
      <p>${esc(t.synopsis)}</p>
      <div class="muted small">${t.stats.want} 人準備開追 · ${t.stats.watching} 人追劇中 · ${t.stats.done} 人已完食</div>

      <div class="status-btns">
        ${Object.entries(STATUS).map(([k, v]) => `<button class="btn sm ${t.my_status === k ? "on" : ""}" data-status="${k}">${v}</button>`).join("")}
        ${t.my_status ? `<button class="btn sm ghost" data-status="none">移除</button>` : ""}
        <button class="btn sm ghost" id="add-to-list">＋ 加入片單</button>
      </div>

      <h3>在哪裡看？</h3>
      <div class="avail-list">
        ${t.availability.map((a) => `
          <div class="avail" style="border-color:${a.color}">
            <span class="name">${esc(a.name)}</span>
            ${platBadge(a)}
            ${a.days_left !== null ? `<span class="leaving">剩 ${a.days_left} 天下架</span>` : ""}
            <span class="spacer"></span>
            <a class="btn sm primary" href="/go/${t.id}/${a.platform}" target="_blank" rel="noopener">${a.state === "cinema" ? "查場次" : "前往觀看"} ↗</a>
          </div>`).join("")}
      </div>

      <h3>情境標籤</h3>
      <div class="tags" style="margin-bottom:8px">
        ${t.all_tags.map((g) => `<span class="tag" data-tag="${esc(g.tag)}">#${esc(g.tag)} <span class="muted">${g.n}</span></span>`).join("")}
      </div>
      <form id="tag-form" class="row"><input class="input" name="tag" maxlength="12" placeholder="新增標籤，如：適合下班看" style="flex:1"><button class="btn sm">新增</button></form>
    </div>
  </div>

  <h3 style="margin-top:24px">微影評 <span class="muted small">（100 字以內）</span></h3>
  <form id="review-form" class="panel" style="margin-bottom:14px">
    <textarea class="input" name="body" maxlength="100" rows="2" placeholder="一句話說說你的感想…" required></textarea>
    <div class="row" style="margin-top:8px">
      <label class="small"><input type="checkbox" name="spoiler"> 含劇透（開啟防雷遮罩）</label>
      <span class="spacer"></span><span class="counter" id="rv-count">0/100</span>
      <button class="btn sm primary">發表</button>
    </div>
  </form>
  <div class="feed">
    ${t.reviews.length ? t.reviews.map((r) => `
      <div class="post"><span class="avatar">${esc(r.avatar)}</span><div class="post-main">
        <div class="post-head"><b>${esc(r.display_name)}</b><span class="time">${timeAgo(r.created_at)}</span></div>
        ${r.spoiler ? `<div class="review-body spoiler"><span class="spoiler-text">${esc(r.body)}</span></div>` : `<div class="review-body">${esc(r.body)}</div>`}
      </div></div>`).join("") : `<div class="muted small">還沒有人寫短評，來當第一個吧！</div>`}
  </div>`);

  $$("[data-status]").forEach((b) => (b.onclick = async () => {
    if (needLogin()) return;
    await api(`/api/titles/${t.id}/status`, { method: "POST", body: { status: b.dataset.status } });
    toast(b.dataset.status === "none" ? "已移除" : `已標記為「${STATUS[b.dataset.status]}」`);
    openTitle(t.id);
    refreshBehind();
  }));
  $("#add-to-list").onclick = () => !needLogin() && pickList(t);
  $("#tag-form").onsubmit = async (e) => {
    e.preventDefault();
    if (needLogin()) return;
    try {
      await api(`/api/titles/${t.id}/tags`, { method: "POST", body: { tag: e.target.tag.value } });
      openTitle(t.id);
    } catch (err) { toast(err.message); }
  };
  const ta = $("#review-form textarea");
  ta.oninput = () => ($("#rv-count").textContent = `${ta.value.length}/100`);
  $("#review-form").onsubmit = async (e) => {
    e.preventDefault();
    if (needLogin()) return;
    try {
      await api(`/api/titles/${t.id}/reviews`, { method: "POST", body: { body: ta.value, spoiler: e.target.spoiler.checked } });
      toast("短評已發表");
      openTitle(t.id);
    } catch (err) { toast(err.message); }
  };
}
function refreshBehind() {
  const r = location.hash.split("?")[0];
  if (!r.startsWith("#/lists/")) route();
}
async function pickList(t) {
  const lists = await api("/api/lists");
  openModal(`
    <h2>把《${esc(t.title)}》加入片單</h2>
    <div class="list-items">
      ${lists.map((l) => `<button class="btn" data-pick="${l.id}" style="text-align:left">${esc(l.name)} <span class="muted small">· ${l.items} 部</span></button>`).join("")}
    </div>
    <form id="new-list" class="row" style="margin-top:14px">
      <input class="input" name="name" placeholder="或建立新片單，如：週末配飯專用" maxlength="40" style="flex:1" required>
      <button class="btn primary">建立並加入</button>
    </form>`, true);
  const add = async (lid) => {
    await api(`/api/lists/${lid}/items`, { method: "POST", body: { title_id: t.id } });
    closeModal();
    toast("已加入片單");
  };
  $$("[data-pick]").forEach((b) => (b.onclick = () => add(b.dataset.pick)));
  $("#new-list").onsubmit = async (e) => {
    e.preventDefault();
    const { id } = await api("/api/lists", { method: "POST", body: { name: e.target.name.value } });
    add(id);
  };
}

/* ---------------- 頁面：首頁 ---------------- */
async function adBanner() {
  const ad = await api("/api/ad");
  if (!ad) return "";
  return `
  <div class="ad panel" data-title="${ad.title_id}">
    <div class="ad-poster" style="${posterBg(ad.hue)}"></div>
    <div style="flex:1"><span class="ad-label">廣告版位</span> <b>${esc(ad.text)}</b>
      <div class="small muted">升級 Pro 即可享受無廣告純淨體驗</div></div>
    <a class="btn sm" href="#/pro" onclick="event.stopPropagation()">去除廣告</a>
  </div>`;
}
async function viewHome() {
  const [all, tags, top, ad] = await Promise.all([api("/api/search"), api("/api/tags"), api("/api/reviews/top"), adBanner()]);
  const leaving = all.filter((t) => t.availability.some((a) => a.days_left !== null && a.days_left <= 14));
  let rec = "";
  if (state.me) {
    const r = await api("/api/recommendations");
    rec = `
      <section class="section"><div class="section-head"><h2>為你推薦</h2><span class="muted small">與你品味相近的使用者也在看</span></div>${grid(r.for_you.slice(0, 6))}</section>
      ${r.friends_trending.length ? `<section class="section"><div class="section-head"><h2>好友圈熱議中 🔥</h2><span class="muted small">最近 7 天好友討論度上升</span></div>${grid(r.friends_trending.slice(0, 6))}</section>` : ""}`;
  }
  const cinema = all.filter((t) => t.availability.some((a) => a.state === "cinema"));
  const streaming = all.filter((t) => !t.availability.some((a) => a.state === "cinema"));
  // 有短評時顯示熱門短評；還沒有短評時改顯示最新作品
  const stickers = top.length
    ? top.slice(0, 3).map((a, i) => `
      <div class="sticker s${i + 1} float pop p${i + 1}" data-title="${a.title_id}">
        <div class="who"><span class="avatar">${esc(a.avatar)}</span>${esc(a.display_name)}</div>
        <div class="what">評《<b>${esc(a.title)}</b>》：「${esc(a.body)}」</div>
        <span class="hype">🔥 狂推 ${a.reactions.hype || 0}</span>
      </div>`).join("")
    : [cinema[0], streaming[0], cinema[1]].filter(Boolean).map((t, i) => `
      <div class="sticker s${i + 1} float pop p${i + 1}" data-title="${t.id}">
        <div class="who"><span class="avatar">${t.availability.some((a) => a.state === "cinema") ? "🎬" : "📺"}</span>${t.availability.some((a) => a.state === "cinema") ? "院線新片" : "串流新作"}</div>
        <div class="what">《<b>${esc(t.title)}</b>》<br>${esc(t.genres.replaceAll(",", " / "))}</div>
        <span class="hype">${releasedLabel(t)}${esc(t.availability[0]?.name || "")}</span>
      </div>`).join("");
  view.innerHTML = `
    <section class="hero">
      <div>
        <h1 class="pop">別再<span class="strike">切 5 個 App</span><br>找一部劇了，<br><span class="hl">一起追</span>就好。</h1>
        <p class="pop p1">搜一次就知道哪個平台能看、哪裡要租、什麼時候下架。再看看朋友在追什麼、哪部被狂推、哪部要避雷。</p>
        <form class="searchbar pop p2" id="hero-search">
          <input class="input" name="q" placeholder="輸入片名、演員或導演…" autocomplete="off">
          <button class="btn primary">搜尋</button>
        </form>
        <div class="hero-plats pop p3">${state.platforms.map((p) => `<span>${esc(p.name)}</span>`).join("")}</div>
      </div>
      <div class="hero-stack">${stickers}</div>
    </section>
    ${ad}
    ${rec}
    <section class="section"><div class="section-head"><h2>用心情找片</h2><span class="muted small">社群共創的情境標籤</span></div>
      <div class="tagcloud">${tags.map((g) => `<span class="tag" data-tag="${esc(g.tag)}">#${esc(g.tag)}</span>`).join("")}</div></section>
    <section class="section"><div class="section-head"><h2>院線新片 🎬</h2><span class="muted small">近一個月上映</span></div>${grid(cinema)}</section>
    <section class="section"><div class="section-head"><h2>串流新作 📺</h2><span class="muted small">近一個月上線</span></div>${grid(streaming)}</section>
    <section class="section"><div class="section-head"><h2>熱門短評</h2><span class="muted small">高讚、零劇透</span></div>
      ${top.length ? `<div class="feed" style="max-width:none;display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr))">${top.map(post).join("")}</div>`
        : `<div class="empty">還沒有短評，點開任何一部作品，成為第一個寫短評的人！</div>`}</section>
    ${leaving.length ? `<section class="section"><div class="section-head"><h2>即將下架 ⏳</h2><span class="muted small">再不看就沒了</span></div>${grid(leaving)}</section>` : ""}`;
  $("#hero-search").onsubmit = (e) => {
    e.preventDefault();
    location.hash = "#/search?q=" + encodeURIComponent(e.target.q.value);
  };
}

/* ---------------- 頁面：搜尋 ---------------- */
async function viewSearch(params) {
  const q = params.get("q") || "", tag = params.get("tag") || "", platform = params.get("platform") || "";
  const mine = params.get("mine") === "1";
  const qs = new URLSearchParams({ q, tag, platform, mine: mine ? "true" : "false" });
  const [results, tags] = await Promise.all([api("/api/search?" + qs), api("/api/tags")]);
  const go = (patch) => {
    const p = new URLSearchParams({ q, tag, platform, mine: mine ? "1" : "", ...patch });
    [...p.keys()].forEach((k) => !p.get(k) && p.delete(k));
    location.hash = "#/search?" + p;
  };
  view.innerHTML = `
    <h1>全局搜尋</h1>
    <form class="searchbar" id="s-form">
      <input class="input" name="q" value="${esc(q)}" placeholder="片名、演員、導演或類型…" autofocus autocomplete="off">
      <button class="btn primary">搜尋</button>
    </form>
    <div class="filters">
      <span class="chip ${!platform ? "on" : ""}" data-plat="">全部平台</span>
      ${state.platforms.map((p) => `<span class="chip ${platform === p.code ? "on" : ""}" data-plat="${p.code}">${esc(p.name)}</span>`).join("")}
      ${state.me ? `<span class="chip ${mine ? "on" : ""}" id="mine">✓ 只看我的訂閱能看的</span>` : ""}
    </div>
    <div class="filters">
      <span class="muted small">情境：</span>
      ${tags.map((g) => `<span class="tag ${tag === g.tag ? "on" : ""}" data-ftag="${esc(g.tag)}">#${esc(g.tag)}</span>`).join("")}
    </div>
    <p class="muted small">找到 ${results.length} 部作品${tag ? `・標籤 #${esc(tag)}` : ""}</p>
    ${grid(results)}`;
  $("#s-form").onsubmit = (e) => { e.preventDefault(); go({ q: e.target.q.value }); };
  $$("[data-plat]").forEach((c) => (c.onclick = () => go({ platform: c.dataset.plat })));
  $$("[data-ftag]").forEach((c) => (c.onclick = () => go({ tag: tag === c.dataset.ftag ? "" : c.dataset.ftag })));
  const m = $("#mine");
  if (m) m.onclick = () => go({ mine: mine ? "" : "1" });
}

/* ---------------- 頁面：動態牆 ---------------- */
async function viewFeed() {
  if (!state.me) return loginWall("登入後就能看到好友的追劇動態");
  const feed = await api("/api/feed");
  view.innerHTML = `
    <div class="two-col">
      <div>
        <h1>即時觀影動態牆</h1>
        <div class="feed">${feed.length ? feed.map(post).join("") : `<div class="empty">追蹤幾位好友，動態就會出現在這裡</div>`}</div>
      </div>
      <aside class="side">
        <div class="panel">
          <h3>找好友</h3>
          <form id="u-form" class="row"><input class="input" name="q" placeholder="搜尋帳號或暱稱" style="flex:1"><button class="btn sm">搜尋</button></form>
          <div id="u-list" style="margin-top:8px"></div>
        </div>
      </aside>
    </div>`;
  const loadUsers = async (q = "") => {
    const users = await api("/api/users?q=" + encodeURIComponent(q));
    $("#u-list").innerHTML = users.map((u) => `
      <div class="user-row"><span class="avatar">${esc(u.avatar)}</span>
        <div style="flex:1"><b>${esc(u.display_name)}</b><div class="small muted">@${esc(u.username)}</div></div>
        <button class="btn sm ${u.following ? "" : "primary"}" data-follow="${esc(u.username)}">${u.following ? "已追蹤" : "追蹤"}</button>
      </div>`).join("") || `<p class="muted small">找不到使用者</p>`;
    $$("[data-follow]").forEach((b) => (b.onclick = async () => {
      await api(`/api/users/${b.dataset.follow}/follow`, { method: "POST" });
      viewFeed();
    }));
  };
  $("#u-form").onsubmit = (e) => { e.preventDefault(); loadUsers(e.target.q.value); };
  loadUsers();
}

/* ---------------- 頁面：共同編輯片單 ---------------- */
async function viewLists() {
  if (!state.me) return loginWall("登入後可以和好友一起編輯片單");
  const lists = await api("/api/lists");
  view.innerHTML = `
    <div class="section-head"><h1 style="margin:0">共同編輯片單</h1></div>
    <p class="muted">和好友一起規劃「跨年夜驚悚片馬拉松」或「週末配飯專用」，大家都能加片、留言討論。</p>
    <form id="nl" class="row" style="margin:16px 0 24px;max-width:520px">
      <input class="input" name="name" placeholder="新片單名稱" maxlength="40" required style="flex:1"><button class="btn primary">建立片單</button>
    </form>
    <div class="list-grid">
      ${lists.map((l) => `
        <a class="panel list-card" href="#/lists/${l.id}">
          <h3>${esc(l.name)}</h3>
          <div class="muted small">${l.items} 部作品 · ${l.members} 位成員</div>
        </a>`).join("") || `<div class="empty">還沒有片單</div>`}
    </div>`;
  $("#nl").onsubmit = async (e) => {
    e.preventDefault();
    const { id } = await api("/api/lists", { method: "POST", body: { name: e.target.name.value } });
    location.hash = "#/lists/" + id;
  };
}
async function viewListDetail(id) {
  if (!state.me) return loginWall("請先登入");
  let l;
  try { l = await api(`/api/lists/${id}`); } catch (err) { view.innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  view.innerHTML = `
    <a href="#/lists" class="muted small">← 所有片單</a>
    <h1 style="margin-top:8px">${esc(l.name)}</h1>
    <div class="row" style="margin-bottom:20px">
      ${l.members.map((m) => `<span class="avatar" title="${esc(m.display_name)}">${esc(m.avatar)}</span>`).join("")}
      <form id="inv" class="row"><input class="input" name="u" placeholder="邀請好友帳號" style="width:170px"><button class="btn sm">邀請</button></form>
    </div>
    <div class="two-col">
      <div>
        <div class="panel" style="margin-bottom:16px">
          <form id="add-item" class="row" style="position:relative">
            <input class="input" name="q" id="item-q" placeholder="搜尋作品加入片單…" autocomplete="off" style="flex:1">
          </form>
          <div id="item-sugg" class="list-items" style="margin-top:8px"></div>
        </div>
        <div class="list-items">
          ${l.items.map((t, i) => `
            <div class="list-item">
              <b class="muted">${i + 1}</b>
              <div class="mini-poster" style="${posterBg(t.hue)}"></div>
              <div style="flex:1;min-width:0">
                <div class="post-title" data-title="${t.id}">${esc(t.title)}</div>
                <div class="plats" style="margin-top:4px">${t.availability.map(platBadge).join("")}</div>
                <div class="small muted">由 ${esc(t.added_by_name || "—")} 加入</div>
              </div>
              <button class="btn sm ghost" data-rm="${t.id}">移除</button>
            </div>`).join("") || `<div class="empty">片單還是空的，搜尋作品加進來吧</div>`}
        </div>
      </div>
      <aside class="side panel">
        <h3>片單討論</h3>
        <div>${l.comments.map((c) => `<div class="comment"><b>${esc(c.avatar)} ${esc(c.display_name)}</b>　${esc(c.body)}<div class="time">${timeAgo(c.created_at)}</div></div>`).join("") || `<p class="muted small">還沒有留言</p>`}</div>
        <form id="cm" class="row" style="margin-top:10px"><input class="input" name="body" maxlength="200" placeholder="留言…" required style="flex:1"><button class="btn sm primary">送出</button></form>
      </aside>
    </div>`;
  $("#inv").onsubmit = async (e) => {
    e.preventDefault();
    try { await api(`/api/lists/${id}/members`, { method: "POST", body: { username: e.target.u.value } }); toast("已加入成員"); viewListDetail(id); }
    catch (err) { toast(err.message); }
  };
  $("#cm").onsubmit = async (e) => {
    e.preventDefault();
    await api(`/api/lists/${id}/comments`, { method: "POST", body: { body: e.target.body.value } });
    viewListDetail(id);
  };
  $$("[data-rm]").forEach((b) => (b.onclick = async () => { await api(`/api/lists/${id}/items/${b.dataset.rm}`, { method: "DELETE" }); viewListDetail(id); }));
  $("#add-item").onsubmit = (e) => e.preventDefault();
  let timer;
  $("#item-q").oninput = (e) => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = e.target.value.trim();
      if (!q) return ($("#item-sugg").innerHTML = "");
      const res = (await api("/api/search?q=" + encodeURIComponent(q))).slice(0, 5);
      $("#item-sugg").innerHTML = res.map((t) => `<button class="btn" data-add="${t.id}" style="text-align:left">＋ ${esc(t.title)} <span class="muted small">${t.year}</span></button>`).join("") || `<span class="muted small">沒有結果</span>`;
      $$("[data-add]").forEach((b) => (b.onclick = async () => {
        await api(`/api/lists/${id}/items`, { method: "POST", body: { title_id: +b.dataset.add } });
        viewListDetail(id);
      }));
    }, 250);
  };
}

/* ---------------- 頁面：我的 ---------------- */
async function viewMe() {
  if (!state.me) return loginWall("登入後查看你的追劇紀錄與年度總結");
  const [sum, all, orders] = await Promise.all([api("/api/summary"), api("/api/search"), api("/api/orders")]);
  const me = state.me;
  const byStatus = (s) => all.filter((t) => t.my_status === s);
  view.innerHTML = `
    <div class="row" style="margin-bottom:24px">
      <span class="avatar" style="width:64px;height:64px;font-size:2rem">${esc(me.avatar)}</span>
      <div><h1 style="margin:0">${esc(me.display_name)} ${me.plan === "pro" ? `<span class="pro-badge">PRO</span>` : ""}</h1>
        <div class="muted small">@${esc(me.username)}${me.plan === "pro" ? ` · Pro 有效至 ${me.pro_until.slice(0, 10)}` : ""}</div></div>
    </div>

    <section class="section panel">
      <h2>我訂閱的平台</h2>
      <p class="muted small">設定後，搜尋結果會標示「✓ 已訂閱」，一眼看出哪些片現在就能看。</p>
      <div class="plat-pick">
        ${state.platforms.map((p) => `<span class="chip ${me.platforms.includes(p.code) ? "on" : ""}" data-pp="${p.code}">${esc(p.name)} <span class="small">$${p.price}/月</span></span>`).join("")}
      </div>
      <p class="small muted" style="margin-top:10px">目前每月串流支出：<b style="color:var(--text)">$${state.platforms.filter((p) => me.platforms.includes(p.code)).reduce((s, p) => s + p.price, 0)}</b></p>
    </section>

    <div class="two-col">
      <div>
        ${["watching", "want", "done"].map((s) => `
          <section class="section"><div class="section-head"><h2>${STATUS[s]}</h2><span class="muted small">${byStatus(s).length} 部</span></div>
          ${grid(byStatus(s), "還沒有作品，去搜尋看看吧")}</section>`).join("")}
        <section class="section"><h2>成就徽章</h2>
          <div class="badges">${me.badges.map((b) => `<div class="badge ${b.earned ? "" : "locked"}"><div class="icon">${b.icon}</div><b>${esc(b.name)}</b><div class="small muted">${esc(b.rule)}</div></div>`).join("")}</div>
        </section>
        <section class="section"><h2>訂單紀錄</h2>
          ${orders.length ? `<div class="panel" style="overflow-x:auto"><table class="tbl"><tr><th>訂單編號</th><th>方案</th><th>金額</th><th>狀態</th><th>時間</th></tr>
            ${orders.map((o) => `<tr><td>${esc(o.order_no)}</td><td>${esc(o.plan_name)}</td><td>$${o.amount}</td><td>${o.status === "paid" ? "✅ 已付款" : "待付款"}</td><td>${(o.paid_at || o.created_at).slice(0, 10)}</td></tr>`).join("")}
          </table></div>` : `<p class="muted small">尚無訂單</p>`}
        </section>
      </div>
      <aside class="side">
        <div class="panel">
          <h3>專屬觀影總結圖卡</h3>
          <div class="wrap-card"><canvas id="wrap" width="1080" height="1920"></canvas></div>
          <button class="btn primary" id="dl" style="width:100%;margin-top:12px">下載圖卡，分享到 IG 限動</button>
        </div>
      </aside>
    </div>`;
  $$("[data-pp]").forEach((c) => (c.onclick = async () => {
    const set = new Set(me.platforms);
    set.has(c.dataset.pp) ? set.delete(c.dataset.pp) : set.add(c.dataset.pp);
    await api("/api/me/platforms", { method: "PUT", body: { platforms: [...set] } });
    await loadMe();
    viewMe();
  }));
  drawWrap($("#wrap"), sum);
  $("#dl").onclick = () => {
    const a = document.createElement("a");
    a.download = `CineLoop-${sum.year}-觀影總結.png`;
    a.href = $("#wrap").toDataURL("image/png");
    a.click();
  };
}
function drawWrap(cv, s) {
  const c = cv.getContext("2d");
  const W = 1080, H = 1920;
  const g = c.createLinearGradient(0, 0, W, H);
  g.addColorStop(0, "#2a1b6e"); g.addColorStop(.55, "#120f2b"); g.addColorStop(1, "#5b1640");
  c.fillStyle = g; c.fillRect(0, 0, W, H);
  c.fillStyle = "rgba(255,107,154,.25)"; c.beginPath(); c.arc(920, 260, 320, 0, Math.PI * 2); c.fill();
  c.fillStyle = "rgba(124,108,255,.25)"; c.beginPath(); c.arc(120, 1500, 380, 0, Math.PI * 2); c.fill();
  const F = '"Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif';
  c.fillStyle = "#fff";
  c.font = `800 54px ${F}`; c.fillText("CineLoop 影聚", 90, 150);
  c.font = `500 46px ${F}`; c.fillStyle = "#c8c2ff"; c.fillText(`${s.user.display_name} 的 ${s.year} 觀影總結`, 90, 230);
  const big = (n, label, x, y) => {
    c.fillStyle = "#fff"; c.font = `900 170px ${F}`; c.fillText(n, x, y);
    c.fillStyle = "#c8c2ff"; c.font = `500 42px ${F}`; c.fillText(label, x, y + 66);
  };
  big(String(s.done_count), "部作品完食", 90, 500);
  big(String(s.hours), "小時沉浸時光", 580, 500);
  c.fillStyle = "#fff"; c.font = `700 52px ${F}`; c.fillText("我的年度神劇", 90, 720);
  const titles = s.top_titles.length ? s.top_titles : [{ title: "還在等你的第一部完食", hue: 260 }];
  titles.slice(0, 6).forEach((t, i) => {
    const y = 780 + i * 112;
    c.fillStyle = `hsl(${t.hue} 70% 55%)`; c.fillRect(90, y, 12, 80);
    c.fillStyle = "#fff"; c.font = `600 50px ${F}`; c.fillText(`${i + 1}. ${t.title}`, 130, y + 58);
  });
  const y0 = 1500;
  c.fillStyle = "#fff"; c.font = `700 46px ${F}`;
  c.fillText("最愛類型：" + (s.top_genres.map((g) => g[0]).join("、") || "—"), 90, y0);
  c.fillText("情境：" + (s.top_tags.map((t) => "#" + t).join(" ") || "—"), 90, y0 + 80);
  c.font = `500 44px ${F}`; c.fillStyle = "#ffcf7a";
  c.fillText(s.badges.map((b) => b.icon + " " + b.name).join("   ") || "持續追劇解鎖徽章！", 90, y0 + 170);
  c.fillStyle = "rgba(255,255,255,.6)"; c.font = `400 34px ${F}`; c.fillText("一個入口，追遍所有平台", 90, H - 90);
}

/* ---------------- 頁面：Pro 會員（電子商務） ---------------- */
async function viewPro() {
  const plans = await api("/api/plans");
  const isPro = state.me?.plan === "pro";
  const monthly = plans.find((p) => p.code === "pro_month");
  view.innerHTML = `
    <h1>CineLoop Pro</h1>
    <p class="muted">免費版就能跨平台搜尋與追劇；升級 Pro，解鎖更省錢、更懂你的進階功能。</p>
    ${isPro ? `<div class="panel" style="border-color:var(--ok)">✅ 你目前是 Pro 會員，有效至 <b>${state.me.pro_until.slice(0, 10)}</b>。<button class="btn sm ghost" id="cancel">取消續訂</button></div>` : ""}
    <div class="pricing">
      <div class="panel price-card">
        <h2>免費版</h2><div class="price">$0</div>
        <ul><li>跨平台全局搜尋</li><li>追劇清單、動態牆、短評</li><li>共同編輯片單</li><li>年度觀影總結圖卡</li><li>含廣告版位</li></ul>
        <button class="btn" disabled>${isPro ? "—" : "目前方案"}</button>
      </div>
      ${plans.map((p) => `
        <div class="panel price-card ${p.code === "pro_year" ? "featured" : ""}">
          <h2>${esc(p.name)} ${p.code === "pro_year" ? `<span class="pro-badge">省 ${Math.round((1 - p.amount / (monthly.amount * 12)) * 100)}%</span>` : ""}</h2>
          <div class="price">$${p.amount}<small> / ${p.code === "pro_year" ? "年" : "月"}</small></div>
          <ul><li>無廣告純淨體驗</li><li>AI 深度觀影品味分析報告</li><li>跨平台家庭方案自動分帳</li><li>所有免費版功能</li></ul>
          <button class="btn primary" data-buy="${p.code}">${isPro ? "續訂" : "立即升級"}</button>
        </div>`).join("")}
    </div>
    <div class="two-col even">
      <section class="panel"><h2>🤖 AI 觀影品味報告</h2><div id="report"></div></section>
      <section class="panel"><h2>👨‍👩‍👧 家庭方案分帳計算</h2><div id="split"></div></section>
    </div>`;
  $$("[data-buy]").forEach((b) => (b.onclick = () => !needLogin() && checkout(b.dataset.buy)));
  const cancel = $("#cancel");
  if (cancel) cancel.onclick = async () => toast((await api("/api/subscription/cancel", { method: "POST" })).message);

  // Pro 功能
  if (!isPro) {
    const lock = `<div class="locked-box"><div style="font-size:2rem">🔒</div><p class="muted">Pro 會員專屬功能</p></div>`;
    $("#report").innerHTML = lock;
    $("#split").innerHTML = lock;
    return;
  }
  const r = await api("/api/pro/report");
  const max = Math.max(1, ...r.genres.map((g) => g[1]));
  $("#report").innerHTML = `
    <p>你的觀影人格：<b style="font-size:1.3rem;color:var(--accent-2)">${esc(r.persona)}</b></p>
    <p class="small muted">追劇清單 ${r.total} 部 · 完食率 ${r.finish_rate}% · ${Object.entries(r.kinds).map(([k, v]) => `${esc(k)} ${v}`).join("、")}</p>
    ${r.genres.map(([g, n]) => `<div class="small" style="margin:6px 0">${esc(g)} <span class="muted">${n}</span><div class="bar"><i style="width:${(n / max) * 100}%"></i></div></div>`).join("")}
    ${r.directors.length ? `<p class="small">最常看的導演：${r.directors.map((d) => esc(d[0])).join("、")}</p>` : ""}`;
  const mine = state.platforms.filter((p) => state.me.platforms.includes(p.code));
  const renderSplit = () => {
    let total = 0;
    const rowsHtml = mine.map((p) => {
      const n = Math.max(1, +($(`[data-split="${p.code}"]`)?.value || 1));
      const per = Math.ceil(p.price / n);
      total += per;
      return [p, n, per];
    });
    return { rowsHtml, total };
  };
  $("#split").innerHTML = mine.length ? `
    <p class="small muted">輸入每個平台共用的人數，自動算出每人每月要付多少。</p>
    <table class="tbl"><tr><th>平台</th><th>月費</th><th>共用人數</th><th>每人</th></tr>
      ${mine.map((p) => `<tr><td>${esc(p.name)}</td><td>$${p.price}</td><td><input class="input" type="number" min="1" max="10" value="4" data-split="${p.code}" style="width:70px;padding:4px 8px"></td><td data-per="${p.code}"></td></tr>`).join("")}
    </table><p style="margin-top:10px">你每月只要付：<b id="split-total" style="font-size:1.3rem;color:var(--ok)"></b></p>`
    : `<p class="muted">先到「我的」設定訂閱的平台</p>`;
  const update = () => {
    const { rowsHtml, total } = renderSplit();
    rowsHtml.forEach(([p, , per]) => ($(`[data-per="${p.code}"]`).textContent = "$" + per));
    if ($("#split-total")) $("#split-total").textContent = "$" + total;
  };
  $$("[data-split]").forEach((i) => (i.oninput = update));
  update();
}
async function checkout(planCode) {
  const o = await api("/api/orders", { method: "POST", body: { plan: planCode } });
  openModal(`
    <h2>結帳</h2>
    <div class="panel" style="margin-bottom:14px">
      <div class="row"><span>${esc(o.plan_name)}</span><span class="spacer"></span><b>NT$ ${o.amount}</b></div>
      <div class="small muted">訂單編號 ${esc(o.order_no)}</div>
    </div>
    <p class="small" style="color:var(--warn)">⚠️ 這是模擬金流，請勿輸入真實卡號。測試卡號：4242 4242 4242 4242（成功）、4000 0000 0000 0000（失敗）。</p>
    <form id="pay">
      <label class="field">信用卡號<input class="input" name="card" inputmode="numeric" value="4242 4242 4242 4242" required></label>
      <div class="row"><label class="field" style="flex:1">到期日<input class="input" value="12/30"></label><label class="field" style="flex:1">CVC<input class="input" value="123"></label></div>
      <p id="pay-err" class="small" style="color:var(--danger)"></p>
      <button class="btn primary" style="width:100%">確認付款 NT$ ${o.amount}</button>
    </form>`, true);
  $("#pay").onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    btn.disabled = true;
    try {
      const r = await api(`/api/orders/${o.order_no}/pay`, { method: "POST", body: { card: e.target.card.value } });
      await loadMe();
      openModal(`<div style="text-align:center"><div style="font-size:3rem">🎉</div><h2>付款成功！</h2>
        <p class="muted">交易序號 ${esc(r.payment_ref)}<br>Pro 有效至 ${r.pro_until.slice(0, 10)}</p>
        <button class="btn primary" data-close>開始使用 Pro</button></div>`, true);
      route();
    } catch (err) {
      $("#pay-err").textContent = err.message;
      btn.disabled = false;
    }
  };
}

/* ---------------- 頁面：管理員後台（網址 #/admin，不放在導覽列） ---------------- */
async function viewAdmin() {
  let s;
  try {
    s = await api("/api/admin/stats");
  } catch (err) {
    if (err.status !== 401) throw err;
    view.innerHTML = `
      <div class="panel" style="max-width:380px;margin:40px auto">
        <h2>🔐 管理員後台</h2>
        <form id="admin-form">
          <label class="field">管理員密碼<input class="input" type="password" name="password" required autocomplete="current-password"></label>
          <p id="admin-err" class="small" style="color:var(--danger)"></p>
          <button class="btn primary" style="width:100%">登入後台</button>
        </form>
      </div>`;
    $("#admin-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/admin/login", { method: "POST", body: { password: e.target.password.value } });
        viewAdmin();
      } catch (er) { $("#admin-err").textContent = er.message; }
    };
    return;
  }
  const stat = (n, label) => `<div class="panel"><b style="font-size:1.8rem">${n}</b><div class="muted small">${label}</div></div>`;
  const maxClick = Math.max(1, ...s.clicks_by_platform.map((c) => c.n));
  view.innerHTML = `
    <div class="row" style="margin-bottom:16px"><h1 style="margin:0">管理員後台</h1><span class="spacer"></span>
      <button class="btn sm ghost" id="admin-out">登出後台</button></div>
    <div class="badges" style="grid-template-columns:repeat(auto-fill,minmax(150px,1fr));margin-bottom:24px">
      ${stat(s.users, "會員數")}${stat(s.pro_users, "Pro 會員")}${stat("$" + s.revenue, "訂閱營收")}
      ${stat(s.paid_orders, "已付款訂單")}${stat(s.pending_orders, "待付款訂單")}${stat(s.reviews, "短評數")}${stat(s.lists, "片單數")}
    </div>
    <div class="two-col even" style="margin-bottom:24px">
      <section class="panel"><h2>CPA 導流點擊</h2>
        ${s.clicks_by_platform.map((c) => `<div class="small" style="margin:6px 0">${esc(c.name)} <span class="muted">${c.n}</span><div class="bar"><i style="width:${(c.n / maxClick) * 100}%"></i></div></div>`).join("")}
      </section>
      <section class="panel"><h2>最多人追的作品</h2>
        <table class="tbl">${s.top_titles.map((t) => `<tr><td>${esc(t.title)}</td><td>${t.n} 人</td></tr>`).join("")}</table>
      </section>
    </div>
    <section class="panel" style="margin-bottom:24px;overflow-x:auto"><h2>最近訂單</h2>
      <table class="tbl"><tr><th>訂單編號</th><th>會員</th><th>方案</th><th>金額</th><th>狀態</th><th>時間</th></tr>
      ${s.recent_orders.map((o) => `<tr><td>${esc(o.order_no)}</td><td>@${esc(o.username)}</td><td>${esc(o.plan)}</td><td>$${o.amount}</td><td>${o.status === "paid" ? "✅ 已付款" : "待付款"}</td><td>${o.created_at.slice(0, 16).replace("T", " ")}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">尚無訂單</td></tr>`}
      </table></section>
    <section class="panel" style="overflow-x:auto"><h2>最新會員</h2>
      <table class="tbl"><tr><th>帳號</th><th>暱稱</th><th>方案</th><th>註冊時間</th></tr>
      ${s.recent_users.map((u) => `<tr><td>@${esc(u.username)}</td><td>${esc(u.display_name)}</td><td>${u.plan === "pro" ? "Pro" : "免費"}</td><td>${u.created_at.slice(0, 10)}</td></tr>`).join("")}
      </table></section>`;
  $("#admin-out").onclick = async () => { await api("/api/admin/logout", { method: "POST" }); viewAdmin(); };
}

function loginWall(msg) {
  view.innerHTML = `<div class="empty"><div style="font-size:3rem">🍿</div><p>${esc(msg)}</p><button class="btn primary" id="lw">登入／註冊</button></div>`;
  $("#lw").onclick = () => openAuth();
}

/* ---------------- 路由 ---------------- */
async function route() {
  const [path, query] = (location.hash.slice(1) || "/").split("?");
  const params = new URLSearchParams(query || "");
  const seg = path.split("/").filter(Boolean);
  const name = seg[0] || "home";
  $$("#mainnav a").forEach((a) => a.classList.toggle("active", a.dataset.route === name));
  try {
    if (name === "home") await viewHome();
    else if (name === "search") await viewSearch(params);
    else if (name === "feed") await viewFeed();
    else if (name === "lists" && seg[1]) await viewListDetail(seg[1]);
    else if (name === "lists") await viewLists();
    else if (name === "me") await viewMe();
    else if (name === "pro") await viewPro();
    else if (name === "admin") await viewAdmin();
    else view.innerHTML = `<div class="empty">找不到頁面</div>`;
  } catch (err) {
    if (err.status === 401) { await loadMe(); return loginWall("請重新登入"); }
    view.innerHTML = `<div class="empty">載入失敗：${esc(err.message)}</div>`;
  }
}
window.addEventListener("hashchange", () => { route(); window.scrollTo(0, 0); });

(async function init() {
  state.platforms = await api("/api/platforms");
  await loadMe();
  route();
})();
