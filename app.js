/* CineLoop 影聚 前端（原生 JavaScript，無需建置工具） */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const view = $("#view");

const state = { me: null, platforms: [], config: {} };
const TMDB_IMG = "https://image.tmdb.org/t/p/";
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
/* 海報：有 TMDB 圖片就顯示真實海報；沒有（或圖片載入失敗）就顯示 CSS 繪製的設計款海報 */
const POSTER_STYLES = ["sun", "stripe", "burst", "frame"];
function posterImg(t, size) {
  return t.poster
    ? `<img class="poster-img" src="${TMDB_IMG}${size}${esc(t.poster)}" alt="《${esc(t.title)}》海報" loading="lazy" decoding="async" data-onerr="remove">`
    : "";
}
function poster(t, { extra = "", cls = "" } = {}) {
  const id = t.id ?? t.title_id ?? 0;
  const style = POSTER_STYLES[id % POSTER_STYLES.length];
  const date = t.released ? t.released.replaceAll("-", ".") : "";
  const dir = (t.director || "").split(",")[0].trim();
  const credit = dir && dir !== "—" ? `導演 ${esc(dir)}` : "";
  return `
    <div class="poster art-${style} ${cls}" style="--h:${t.hue ?? 260}">
      <div class="art-layer" aria-hidden="true"><i></i></div>
      <div class="art-text">
        ${t.original && t.original !== t.title ? `<span class="art-orig">${esc(t.original)}</span>` : ""}
        <span class="art-title">${esc(t.title)}</span>
        ${credit || date ? `<span class="art-credit">${credit}${credit && date ? "　" : ""}${date}</span>` : ""}
      </div>
      ${posterImg(t, "w342")}
      ${extra}
    </div>`;
}
function miniPoster(t, cls = "mini-poster") {
  const id = t.id ?? t.title_id ?? 0;
  return `<div class="${cls} poster-mini art-${POSTER_STYLES[id % POSTER_STYLES.length]}" style="--h:${t.hue ?? 260}">
    <div class="art-layer" aria-hidden="true"><i></i></div>${posterImg(t, "w92")}</div>`;
}
function pwField(name, label, autocomplete, extra = "") {
  return `<label class="field">${label}<span class="pw-wrap">
    <input class="input" name="${name}" type="password" required autocomplete="${autocomplete}" ${extra}>
    <button type="button" class="pw-eye" data-eye aria-label="顯示密碼" title="顯示密碼">👁</button></span></label>`;
}
function stars(avg, count) {
  if (!count) return "";
  return `<span class="stars-mini" title="${count} 人評分">★ ${Number(avg).toFixed(1)}<span class="muted"> (${count})</span></span>`;
}
function userLink(username, label) {
  return `<a class="user-link" href="#/u/${encodeURIComponent(username)}">${label}</a>`;
}
function money(n) { return "NT$ " + Number(n || 0).toLocaleString("zh-TW"); }
function fmtDate(iso) { return iso ? new Date(iso).toLocaleString("zh-TW", { dateStyle: "medium", timeStyle: "short" }) : "—"; }
async function copyText(text, okMsg = "已複製") {
  try { await navigator.clipboard.writeText(text); toast(okMsg); }
  catch { prompt("複製下面的文字：", text); }
}
/* 搜尋自動完成：輸入時跳出建議片名，可用上下鍵選、Enter 開啟 */
function attachSuggest(input) {
  const box = document.createElement("div");
  box.className = "suggest";
  box.hidden = true;
  input.parentNode.style.position = "relative";
  input.insertAdjacentElement("afterend", box);
  input.setAttribute("autocomplete", "off");
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  let timer, items = [], idx = -1;
  const paint = () => {
    box.innerHTML = items.map((t, i) => `
      <button type="button" class="suggest-item ${i === idx ? "on" : ""}" data-sug="${t.id}">
        ${miniPoster(t, "suggest-poster")}
        <span><b>${esc(t.title)}</b><span class="muted small"> ${esc(t.kind)} · ${t.year}${t.original && t.original !== t.title ? " · " + esc(t.original) : ""}</span></span>
      </button>`).join("");
    box.hidden = !items.length;
  };
  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = input.value.trim();
      items = q ? await api("/api/suggest?q=" + encodeURIComponent(q)) : [];
      idx = -1;
      paint();
    }, 180);
  });
  input.addEventListener("keydown", (e) => {
    if (box.hidden) return;
    if (e.key === "ArrowDown") { idx = Math.min(items.length - 1, idx + 1); paint(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { idx = Math.max(-1, idx - 1); paint(); e.preventDefault(); }
    else if (e.key === "Enter" && idx >= 0) { e.preventDefault(); box.hidden = true; openTitle(items[idx].id); }
    else if (e.key === "Escape") { box.hidden = true; }
  });
  input.addEventListener("blur", () => setTimeout(() => (box.hidden = true), 150));
  box.addEventListener("mousedown", (e) => {
    const b = e.target.closest("[data-sug]");
    if (b) { e.preventDefault(); box.hidden = true; openTitle(b.dataset.sug); }
  });
}
/* 深色模式 */
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("theme", t); } catch {}
  $("#theme-btn").textContent = t === "dark" ? "☀️" : "🌙";
  document.querySelector('meta[name="theme-color"]').content = t === "dark" ? "#16130f" : "#fff6e9";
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
    ${poster(t, { extra: `<span class="kind">${esc(t.kind)} · ${t.year}</span>
      ${t.my_status ? `<span class="mystatus">${STATUS[t.my_status]}</span>` : ""}` })}
    ${t.poster ? `<div class="card-title">${esc(t.title)}</div>` : ""}
    <div class="card-body">
      <div class="card-meta">${releasedLabel(t)}${esc(t.genres.replaceAll(",", " / "))} ${stars(t.rating_avg, t.rating_count)}</div>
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
    <a class="avatar" href="#/u/${encodeURIComponent(a.username)}">${esc(a.avatar)}</a>
    <div class="post-main">
      <div class="post-head"><b>${userLink(a.username, esc(a.display_name))}</b>${head}</div>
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
// 圖片載入失敗：移除圖片（海報會退回 CSS 設計款）。用事件委派取代 onerror 屬性，才能啟用 CSP
document.addEventListener("error", (e) => {
  const img = e.target;
  if (!(img instanceof HTMLImageElement) || !img.dataset.onerr) return;
  if (img.dataset.onerr === "parent") img.parentNode?.remove();
  else img.remove();
}, true);

document.addEventListener("click", async (e) => {
  const el = e.target;
  if (el.closest("[data-close]")) return closeModal();
  if (el.closest(".ad-remove")) return;   // 「去除廣告」按鈕直接前往 Pro 頁，不要打開作品
  const delRev = el.closest("[data-del-review]");
  if (delRev) {
    if (!confirm("確定要刪除這則短評嗎？")) return;
    try {
      await api(`/api/reviews/${delRev.dataset.delReview}`, { method: "DELETE" });
      toast("短評已刪除");
      openTitle(delRev.dataset.title);
    } catch (err) { toast(err.message); }
    return;
  }
  const eye = el.closest("[data-eye]");
  if (eye) {
    const input = eye.previousElementSibling;
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    eye.classList.toggle("on", show);
    eye.setAttribute("aria-label", show ? "隱藏密碼" : "顯示密碼");
    return;
  }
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
function openAuth(mode = "login", ref = "") {
  const isLogin = mode === "login";
  openModal(`
    <h2>${isLogin ? "登入 CineLoop" : "建立帳號"}</h2>
    <p class="muted small">${isLogin ? "示範帳號：alice／bob／carol，密碼 demo1234" : "帳號限英數字與底線，密碼至少 8 碼"}</p>
    <form id="auth-form">
      ${isLogin ? "" : `<label class="field">暱稱<input class="input" name="display_name" required maxlength="30"></label>`}
      <label class="field">帳號<input class="input" name="username" required autocomplete="username"></label>
      ${isLogin ? "" : `<label class="field">Email <span class="muted small">（選填，忘記密碼時用來寄重設連結）</span><input class="input" name="email" type="email" maxlength="254" autocomplete="email"></label>`}
      ${isLogin ? "" : `<label class="field">好友邀請碼 <span class="muted small">（選填，填了你和好友都送 7 天 Pro）</span><input class="input" name="ref" maxlength="12" value="${esc(ref)}" style="text-transform:uppercase"></label>`}
      ${pwField("password", "密碼", isLogin ? "current-password" : "new-password", isLogin ? "" : 'minlength="8"')}
      ${isLogin ? `<p class="small" style="text-align:right;margin:-6px 0 10px"><a href="#" id="forgot-link" class="link">忘記密碼？</a></p>` : ""}
      <p id="auth-err" class="small err"></p>
      <button class="btn primary" style="width:100%">${isLogin ? "登入" : "註冊並登入"}</button>
    </form>
    <p class="small muted" style="text-align:center;margin-top:14px">
      ${isLogin ? `還沒有帳號？<a href="#" id="auth-switch" class="link">免費註冊</a>`
                : `已經有帳號？<a href="#" id="auth-switch" class="link">登入</a>`}
    </p>
    ${isLogin ? "" : `<p class="small muted" style="text-align:center">註冊即表示你同意<a class="link" href="#/legal/terms">服務條款</a>與<a class="link" href="#/legal/privacy">隱私權政策</a></p>`}`, true);
  $("#auth-switch").onclick = (e) => { e.preventDefault(); openAuth(isLogin ? "register" : "login"); };
  if (isLogin) $("#forgot-link").onclick = (e) => { e.preventDefault(); openForgot(e.target.closest("form").username.value); };
  $("#auth-form").onsubmit = async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    if (!body.email) delete body.email;
    if (!body.ref) delete body.ref;
    try {
      const r = await api(isLogin ? "/api/login" : "/api/register", { method: "POST", body });
      closeModal();
      await loadMe();
      toast(isLogin ? "歡迎回來！" : r.referral_bonus
        ? (r.inviter_rewarded ? `註冊成功！你和好友都獲得 ${r.referral_bonus} 天 Pro 🎉` : `註冊成功！你獲得 ${r.referral_bonus} 天 Pro 🎉`)
        : "註冊成功，先去「我的」設定你訂閱的平台吧");
      route();
    } catch (err) {
      $("#auth-err").textContent = err.message;
    }
  };
}
/* ---------------- 忘記密碼 ---------------- */
function openForgot(prefill = "") {
  openModal(`
    <h2>忘記密碼</h2>
    <p class="muted small">輸入你的帳號或註冊時填的 Email，我們會寄一封重設密碼的信給你，連結 30 分鐘內有效。</p>
    <form id="forgot-form">
      <label class="field">帳號或 Email<input class="input" name="account" required maxlength="254" value="${esc(prefill)}" autocomplete="username"></label>
      <p id="forgot-err" class="small err"></p>
      <button class="btn primary" style="width:100%">寄送重設連結</button>
    </form>
    <p class="small muted" style="text-align:center;margin-top:14px"><a href="#" id="back-login" class="link">← 回到登入</a></p>`, true);
  $("#back-login").onclick = (e) => { e.preventDefault(); openAuth("login"); };
  $("#forgot-form").onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    btn.disabled = true;
    try {
      const r = await api("/api/password/forgot", { method: "POST", body: { account: e.target.account.value } });
      openModal(`<div style="text-align:center"><div style="font-size:3rem">📮</div><h2>請到信箱收信</h2>
        <p class="muted">${esc(r.message)}</p>
        <p class="small muted">沒收到？檢查垃圾郵件匣。註冊時沒有填 Email 的帳號無法用這個方式重設，請聯絡客服。</p>
        <button class="btn primary" id="to-login">回到登入</button></div>`, true);
      $("#to-login").onclick = () => openAuth("login");
    } catch (err) {
      $("#forgot-err").textContent = err.message;
      btn.disabled = false;
    }
  };
}
async function viewReset(params) {
  const token = params.get("token") || "";
  // 把 token 從網址列移除，避免被截圖或分享出去
  history.replaceState(null, "", "#/reset");
  const r = token ? await api("/api/password/reset/check?token=" + encodeURIComponent(token)) : { valid: false };
  if (!r.valid) {
    view.innerHTML = `<div class="panel narrow-panel"><h2>連結已失效</h2>
      <p class="muted">重設連結只能使用一次，而且 30 分鐘後會過期。請重新申請。</p>
      <button class="btn primary" id="again">重新申請忘記密碼</button></div>`;
    $("#again").onclick = () => openForgot();
    return;
  }
  view.innerHTML = `<div class="panel narrow-panel">
    <h2>設定新密碼</h2>
    <p class="muted small">帳號 @${esc(r.username)}，新密碼至少 8 碼。設定完成後，其他裝置會被登出。</p>
    <form id="reset-form">
      ${pwField("password", "新密碼", "new-password", 'minlength="8"')}
      ${pwField("confirm", "再輸入一次", "new-password", 'minlength="8"')}
      <p id="reset-err" class="small err"></p>
      <button class="btn primary" style="width:100%">更新密碼並登入</button>
    </form></div>`;
  $("#reset-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target;
    if (f.password.value !== f.confirm.value) return ($("#reset-err").textContent = "兩次輸入的密碼不一樣");
    try {
      await api("/api/password/reset", { method: "POST", body: { token, password: f.password.value } });
      await loadMe();
      toast("密碼已更新，歡迎回來！");
      location.hash = "#/";
    } catch (err) { $("#reset-err").textContent = err.message; }
  };
}

async function loadMe() {
  state.me = (await api("/api/me")).user;
  const box = $("#userbox");
  if (state.me) {
    box.innerHTML = `
      <button class="bell" id="bell" aria-label="通知">🔔<span class="bell-count" id="bell-count" hidden></span></button>
      <span class="avatar">${esc(state.me.avatar)}</span>
      <span class="uname">${esc(state.me.display_name)}</span>
      ${state.me.plan === "pro" ? `<span class="pro-badge">PRO</span>` : ""}
      <button class="btn sm ghost" id="logout">登出</button>`;
    $("#logout").onclick = async () => { await api("/api/logout", { method: "POST" }); await loadMe(); location.hash = "#/"; route(); };
    $("#bell").onclick = openNotifications;
    refreshBell();
  } else {
    box.innerHTML = `<button class="btn sm primary" id="login-btn">登入／註冊</button>`;
    $("#login-btn").onclick = () => openAuth();
  }
}

/* ---------------- 通知中心 ---------------- */
async function refreshBell() {
  if (!state.me) return;
  try {
    const { unread } = await api("/api/notifications");
    const c = $("#bell-count");
    if (!c) return;
    c.textContent = unread > 9 ? "9+" : unread;
    c.hidden = !unread;
  } catch { /* 通知失敗不影響其他功能 */ }
}
async function openNotifications() {
  const { items } = await api("/api/notifications");
  openModal(`
    <h2>🔔 通知</h2>
    <div class="notif-list">
      ${items.map((n, i) => `
        <button class="notif ${n.unread ? "unread" : ""}" data-n="${i}">
          <span class="notif-icon">${esc(n.icon)}</span>
          <span style="flex:1;text-align:left">${esc(n.text)}<span class="time" style="display:block">${timeAgo(n.created_at)}</span></span>
        </button>`).join("") || `<p class="muted">目前沒有新通知。把想看的片加到「準備開追」，快下架時會提醒你！</p>`}
    </div>`, true);
  $$("[data-n]").forEach((b) => (b.onclick = () => {
    const n = items[+b.dataset.n];
    if (n.title_id) openTitle(n.title_id).catch((err) => toast(err.message));
    else if (n.list_id) { closeModal(); location.hash = "#/lists/" + n.list_id; }
    else if (n.kind === "pro") { closeModal(); location.hash = "#/pro"; }
    else if (n.kind === "referral") { closeModal(); location.hash = "#/me"; }
  }));
  if (items.some((n) => n.unread)) {
    await api("/api/notifications/read", { method: "POST" });
    refreshBell();
  }
}

/* ---------------- 作品詳細 ---------------- */
async function openTitle(id) {
  const t = await api(`/api/titles/${id}`);
  openModal(`
  ${t.backdrop ? `<div class="backdrop"><img src="${TMDB_IMG}w780${esc(t.backdrop)}" alt="《${esc(t.title)}》劇照" data-onerr="parent"></div>` : ""}
  <div class="detail">
    <div>${poster(t, { extra: `<span class="kind">${esc(t.kind)} · ${t.year}</span>` })}
      ${t.trailer ? `<a class="btn sm" style="width:100%;margin-top:14px;text-align:center" href="https://www.youtube.com/watch?v=${encodeURIComponent(t.trailer)}" target="_blank" rel="noopener">▶ 看預告片</a>` : ""}
    </div>
    <div>
      <h2 style="font-size:1.6rem">${esc(t.title)}</h2>
      ${t.original && t.original !== t.title ? `<div class="muted small" style="margin:-6px 0 6px">${esc(t.original)}</div>` : ""}
      <div class="muted small">${esc(t.genres.replaceAll(",", " / "))} · 導演 ${esc(t.director.replaceAll(",", "、"))} · 主演 ${esc(t.cast_list.replaceAll(",", "、"))}</div>
      <p>${esc(t.synopsis)}</p>
      <div class="muted small">${t.stats.want} 人準備開追 · ${t.stats.watching} 人追劇中 · ${t.stats.done} 人已完食</div>
      <div class="rating-box">
        <div class="rating-avg">${t.rating_count ? `<b>★ ${Number(t.rating_avg).toFixed(1)}</b><span class="muted small"> / 5 · ${t.rating_count} 人評分</span>` : `<span class="muted small">還沒有人評分</span>`}</div>
        <div class="star-input" role="radiogroup" aria-label="我的評分">
          ${[1, 2, 3, 4, 5].map((n) => `<button type="button" class="star ${n <= t.my_rating ? "on" : ""}" data-star="${n}" role="radio" aria-checked="${n === t.my_rating}" aria-label="${n} 顆星">★</button>`).join("")}
          <span class="muted small">${t.my_rating ? "你的評分" : "點星星評分"}</span>
          ${t.my_rating ? `<button type="button" class="link small" data-star="0" style="background:none;border:0;cursor:pointer">取消</button>` : ""}
        </div>
      </div>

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
      ${providersNote(t.providers)}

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
        <div class="post-head"><b>${userLink(r.username, esc(r.display_name))}</b> <span class="time">${timeAgo(r.created_at)}</span>
          ${state.me && state.me.username === r.username ? `<button class="btn sm ghost" style="float:right" data-del-review="${r.id}" data-title="${t.id}">刪除</button>` : ""}</div>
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
  $$("[data-star]").forEach((b) => (b.onclick = async () => {
    if (needLogin()) return;
    await api(`/api/titles/${t.id}/rating`, { method: "POST", body: { stars: +b.dataset.star } });
    toast(+b.dataset.star ? `已評 ${b.dataset.star} 顆星` : "已取消評分");
    openTitle(t.id);
    refreshBehind();
  }));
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
    ${miniPoster({ ...ad, id: ad.title_id }, "ad-poster")}
    <div style="flex:1"><span class="ad-label">廣告版位</span> <b>${esc(ad.text)}</b>
      <div class="small muted">升級 Pro 即可享受無廣告純淨體驗</div></div>
    <a class="btn sm ad-remove" href="#/pro">去除廣告</a>
  </div>`;
}
async function viewHome() {
  const [all, tags, top, ad] = await Promise.all([api("/api/search"), api("/api/tags?mood=1"), api("/api/reviews/top"), adBanner()]);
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
        <a class="btn quiz-cta pop p3" href="#/quiz">🎯 30 秒測驗：哪個串流平台最適合我？</a>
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
  attachSuggest($("#hero-search .input"));
  $("#hero-search").onsubmit = (e) => {
    e.preventDefault();
    location.hash = "#/search?q=" + encodeURIComponent(e.target.q.value);
  };
}

/* ---------------- 頁面：搜尋 ---------------- */
/* ---------------- 頁面：搜尋（官方篩選條件 × 社群情境標籤，兩種方式擇一） ---------------- */
const FILTER_KEYS = ["kind", "region", "genre", "released"];
const FILTER_LABELS = { kind: "形式", region: "地區", genre: "類型", released: "上映時間" };
const SEARCH_UI = { open: null, undo: null, notice: "", focus: null };   // 在搜尋頁內切換條件時保留的介面狀態

function searchHash(sel) {
  const p = new URLSearchParams();
  if (sel.q) p.set("q", sel.q);
  if (sel.platform) p.set("platform", sel.platform);
  if (sel.mine) p.set("mine", "1");
  if (sel.sort && sel.sort !== "new") p.set("sort", sel.sort);
  if (sel.tags?.length) p.set("tags", sel.tags.join(","));
  FILTER_KEYS.forEach((k) => sel[k]?.length && p.set(k, sel[k].join(",")));
  const qs = p.toString().replaceAll("%2C", ",");
  return "#/search" + (qs ? "?" + qs : "");
}
function goSearch(next, { notice = "", undo = null, focus = null } = {}) {
  SEARCH_UI.notice = notice;
  SEARCH_UI.undo = undo;
  SEARCH_UI.focus = focus;
  const h = searchHash(next);
  if (location.hash === h) viewSearch(new URLSearchParams(h.split("?")[1] || ""));
  else location.hash = h;
}

async function viewSearch(params) {
  const qs = new URLSearchParams();
  ["q", "platform", "sort", "tags", "kind", "region", "genre", "released", "tag"].forEach((k) => params.get(k) && qs.set(k, params.get(k)));
  if (params.get("mine") === "1") qs.set("mine", "true");
  let r;
  try {
    r = await api("/api/browse?" + qs);
  } catch (err) {
    if (err.status !== 400) throw err;
    params.delete("tags");   // 網址同時帶了兩種條件：保留篩選條件
    location.hash = "#/search?" + params.toString().replaceAll("%2C", ",");
    return;
  }
  const sel = r.selected;
  const canonical = searchHash(sel);
  if (location.hash !== canonical) history.replaceState(null, "", canonical);   // 例如 tag=國片 → region=台灣
  const nFilters = FILTER_KEYS.reduce((n, k) => n + sel[k].length, 0);
  const clone = () => JSON.parse(JSON.stringify(sel));
  const facetBtn = (cat, f, extra = "") => {
    const off = f.count === 0 && !f.selected;
    return `<button type="button" class="fopt ${f.selected ? "on" : ""} ${extra}" data-cat="${cat}" data-v="${esc(f.value)}"
      data-focus="f:${cat}:${esc(f.value)}" aria-pressed="${f.selected}" ${off ? "disabled" : ""}>
      ${cat === "tags" ? "#" : ""}${esc(f.label)} <span class="fcount">${f.count}</span></button>`;
  };
  const tagLabel = sel.tags.length ? `🎭 ${esc(sel.tags[0])}${sel.tags.length > 1 ? ` ＋${sel.tags.length - 1}` : ""}` : "🎭 今天想看什麼感覺？";
  const filterLabel = `🔍 篩選條件${nFilters ? ` (${nFilters})` : ""}`;
  const platName = (code) => (r.facets.platform.find((p) => p.value === code) || {}).label || code;
  const chips = [];
  if (sel.q) chips.push(["q", sel.q, `關鍵字：${sel.q}`]);
  if (sel.platform) chips.push(["platform", sel.platform, `觀看方式：${platName(sel.platform)}`]);
  if (sel.mine) chips.push(["mine", "1", "只看我的訂閱能看的"]);
  sel.tags.forEach((t) => chips.push(["tags", t, `#${t}`]));
  FILTER_KEYS.forEach((k) => sel[k].forEach((v) => chips.push([k, v, `${FILTER_LABELS[k]}：${v}`])));

  view.innerHTML = `
    <h1>全局搜尋</h1>
    <form class="searchbar" id="s-form">
      <input class="input" name="q" value="${esc(sel.q)}" placeholder="片名、演員、導演或類型…" autocomplete="off" aria-label="關鍵字">
      <button class="btn primary">搜尋</button>
    </form>

    <div class="plat-row" role="group" aria-label="觀看方式">
      ${r.facets.platform.map((p) => {
        const on = p.value === "" ? !sel.platform : p.selected;
        return `<button type="button" class="chip ${on ? "on" : ""}" data-plat="${p.value}" data-focus="p:${p.value}" aria-pressed="${on}"
          ${p.count === 0 && !on ? "disabled" : ""}>${esc(p.label)} <span class="fcount">${p.count}</span></button>`;
      }).join("")}
      ${state.me ? `<button type="button" class="chip ${sel.mine ? "on" : ""}" id="mine" data-focus="mine" aria-pressed="${sel.mine}">✓ 只看我的訂閱能看的</button>` : ""}
    </div>

    <div class="find-head"><h2>想找片？</h2><span class="muted small">兩種方式擇一</span></div>
    <div class="find-toggles">
      <button type="button" class="find-btn ${sel.tags.length ? "has" : ""}" id="tg-tags" data-panel="tags" data-focus="panel:tags"
        aria-expanded="${SEARCH_UI.open === "tags"}" aria-controls="panel-tags">${tagLabel}</button>
      <button type="button" class="find-btn ${nFilters ? "has" : ""}" id="tg-filters" data-panel="filters" data-focus="panel:filters"
        aria-expanded="${SEARCH_UI.open === "filters"}" aria-controls="panel-filters">${filterLabel}</button>
    </div>
    <div class="panel find-panel" id="panel-tags" ${SEARCH_UI.open === "tags" ? "" : "hidden"}>
      <p class="small muted">社群大家共創的心情標籤，可以多選（符合任一個就會列出）</p>
      <div class="fopts">${r.facets.tags.map((f) => facetBtn("tags", f)).join("") || `<span class="muted small">還沒有情境標籤</span>`}</div>
    </div>
    <div class="panel find-panel" id="panel-filters" ${SEARCH_UI.open === "filters" ? "" : "hidden"}>
      <p class="small muted">同一類選多個＝符合任一個；不同類之間＝都要符合。數字是「再勾這個會找到幾部」。</p>
      ${FILTER_KEYS.map((k) => `<div class="fgroup"><b class="fgroup-name">${FILTER_LABELS[k]}</b>
        <div class="fopts">${r.facets[k].map((f) => facetBtn(k, f)).join("")}</div></div>`).join("")}
    </div>

    ${SEARCH_UI.notice ? `<div class="search-notice" role="status">${esc(SEARCH_UI.notice)}
      ${SEARCH_UI.undo ? `<button type="button" class="btn sm" id="undo-switch">復原</button>` : ""}</div>` : ""}

    ${chips.length ? `<div class="picked" aria-label="已選條件"><span class="small muted">已選</span>
      ${chips.map(([k, v, label]) => `<span class="picked-chip">${esc(label)}<button type="button" data-rm-cat="${k}" data-rm-v="${esc(v)}"
        aria-label="移除 ${esc(label)}">✕</button></span>`).join("")}
      <button type="button" class="btn sm ghost" id="clear-all">全部清除</button></div>` : ""}

    <div class="row" style="margin:14px 0 12px">
      <p class="muted small" style="margin:0">找到 ${r.total} 部作品</p>
      <span class="spacer"></span>
      <label class="small" style="font-weight:700">排序
        <select class="input select" id="sort">
          <option value="new" ${sel.sort === "new" ? "selected" : ""}>最新上映</option>
          <option value="popular" ${sel.sort === "popular" ? "selected" : ""}>最多人在追</option>
          <option value="rating" ${sel.sort === "rating" ? "selected" : ""}>評分最高</option>
          <option value="leaving" ${sel.sort === "leaving" ? "selected" : ""}>即將下架優先</option>
        </select></label>
    </div>
    ${r.total ? grid(r.results) : `<div class="empty">找不到符合的作品
      ${r.suggestions.length ? `<div class="row" style="justify-content:center;margin-top:12px">${r.suggestions.map((g) =>
        `<button type="button" class="btn sm" data-rm-cat="${g.key}" data-rm-v="${esc(g.value)}">拿掉「${esc(g.label)}」可以找到 ${g.count} 部</button>`).join("")}</div>` : ""}</div>`}`;

  attachSuggest($("#s-form .input"));
  $("#s-form").onsubmit = (e) => { e.preventDefault(); goSearch({ ...clone(), q: e.target.q.value.trim() }); };
  $("#sort").onchange = (e) => goSearch({ ...clone(), sort: e.target.value }, { focus: "sort" });
  $$("[data-plat]").forEach((b) => (b.onclick = () => goSearch({ ...clone(), platform: b.dataset.plat }, { focus: "p:" + b.dataset.plat })));
  const mineBtn = $("#mine");
  if (mineBtn) mineBtn.onclick = () => goSearch({ ...clone(), mine: !sel.mine }, { focus: "mine" });

  // 一次只展開一區：打開一個，另一個自動收起；再點同一個就收起
  $$("[data-panel]").forEach((b) => (b.onclick = () => {
    SEARCH_UI.open = SEARCH_UI.open === b.dataset.panel ? null : b.dataset.panel;
    ["tags", "filters"].forEach((p) => {
      $("#panel-" + p).hidden = SEARCH_UI.open !== p;
      $("#tg-" + p).setAttribute("aria-expanded", String(SEARCH_UI.open === p));
    });
  }));

  // 勾選／取消選項；兩種找片方式互斥，切換時清掉另一邊並提供「復原」
  $$(".fopt[data-cat]").forEach((b) => (b.onclick = () => {
    const cat = b.dataset.cat, v = b.dataset.v, next = clone();
    let notice = "", undo = null;
    if (cat === "tags" && nFilters) {
      FILTER_KEYS.forEach((k) => (next[k] = []));
      notice = "已改用情境找片，篩選條件已清除"; undo = canonical;
    } else if (cat !== "tags" && sel.tags.length) {
      next.tags = [];
      notice = "已改用篩選條件找片，情境標籤已清除"; undo = canonical;
    }
    next[cat] = next[cat].includes(v) ? next[cat].filter((x) => x !== v) : [...next[cat], v];
    goSearch(next, { notice, undo, focus: `f:${cat}:${v}` });
  }));
  const remove = (k, v) => {
    const next = clone();
    if (k === "mine") next.mine = false;
    else if (k === "q" || k === "platform") next[k] = "";
    else next[k] = next[k].filter((x) => x !== v);
    goSearch(next, { focus: "picked" });
  };
  $$("[data-rm-cat]").forEach((b) => (b.onclick = () => remove(b.dataset.rmCat, b.dataset.rmV)));
  const clearAll = $("#clear-all");
  if (clearAll) clearAll.onclick = () => goSearch({ q: "", platform: "", mine: false, sort: sel.sort, tags: [], kind: [], region: [], genre: [], released: [] });
  const undoBtn = $("#undo-switch");
  if (undoBtn) undoBtn.onclick = () => {
    const h = SEARCH_UI.undo;
    SEARCH_UI.notice = ""; SEARCH_UI.undo = null;
    location.hash = h;
  };

  // 重新繪製後，焦點留在剛按的選項上（鍵盤操作不會跑掉）
  if (SEARCH_UI.focus) {
    const f = SEARCH_UI.focus === "sort" ? $("#sort")
      : SEARCH_UI.focus === "picked" ? ($(".picked button") || $("#s-form .input"))
      : $$("[data-focus]").find((el) => el.dataset.focus === SEARCH_UI.focus);
    (f && !f.disabled ? f : $("#s-form .input"))?.focus({ preventScroll: true });
    SEARCH_UI.focus = null;
  }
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
        <div style="flex:1"><b>${userLink(u.username, esc(u.display_name))}</b><div class="small muted">@${esc(u.username)}</div></div>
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
    <div class="row" style="margin-bottom:14px">
      ${l.members.map((m) => `<a class="avatar" href="#/u/${encodeURIComponent(m.username)}" title="${esc(m.display_name)}">${esc(m.avatar)}</a>`).join("")}
      <form id="inv" class="row"><input class="input" name="u" placeholder="邀請好友帳號" style="width:170px"><button class="btn sm">邀請</button></form>
    </div>
    <div class="panel list-tools">
      <form id="date-form" class="row">
        <b>🍿 揪團時間</b>
        <input class="input" type="datetime-local" name="d" value="${esc((l.watch_date || "").slice(0, 16))}" style="width:auto">
        <button class="btn sm">${l.watch_date ? "更新" : "約時間"}</button>
        ${l.watch_date ? `<button type="button" class="btn sm ghost" id="date-clear">取消</button>` : ""}
      </form>
      <div class="row">
        <b>🔗 分享</b>
        ${l.share_token
          ? `<button class="btn sm primary" id="share-copy">複製公開連結</button>
             <a class="btn sm line-btn" href="https://social-plugins.line.me/lineit/share?url=${encodeURIComponent(`${location.origin}/s/${l.share_token}`)}" target="_blank" rel="noopener">分享到 LINE</a>
             <button class="btn sm ghost" id="share-off">停止分享</button>`
          : `<button class="btn sm" id="share-on">產生公開連結</button><span class="muted small">沒登入的人也能看，但不能編輯</span>`}
      </div>
    </div>
    ${l.items.length > 1 ? `<p class="muted small" style="margin:14px 0 8px">👍 每人可以投給想看的片，票數最高的排最前面。</p>` : ""}
    <div class="two-col">
      <div>
        <div class="panel" style="margin-bottom:16px">
          <form id="add-item" class="row" style="position:relative">
            <input class="input" name="q" id="item-q" placeholder="搜尋作品加入片單…" autocomplete="off" style="flex:1">
          </form>
          <div id="item-sugg" class="list-items" style="margin-top:8px"></div>
        </div>
        <div class="list-items">
          ${[...l.items].sort((a, b) => b.votes - a.votes).map((t, i) => `
            <div class="list-item">
              <button class="vote ${t.my_vote ? "on" : ""}" data-vote="${t.id}" aria-label="投票給 ${esc(t.title)}" aria-pressed="${!!t.my_vote}">👍<b>${t.votes}</b></button>
              ${miniPoster(t)}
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
  $$("[data-vote]").forEach((b) => (b.onclick = async () => { await api(`/api/lists/${id}/items/${b.dataset.vote}/vote`, { method: "POST" }); viewListDetail(id); }));
  $("#date-form").onsubmit = async (e) => {
    e.preventDefault();
    await api(`/api/lists/${id}/date`, { method: "PUT", body: { watch_date: e.target.d.value || null } });
    toast(e.target.d.value ? "已約好時間" : "已取消");
    viewListDetail(id);
  };
  if ($("#date-clear")) $("#date-clear").onclick = async () => { await api(`/api/lists/${id}/date`, { method: "PUT", body: { watch_date: null } }); viewListDetail(id); };
  const shareUrl = (tok) => `${location.origin}/s/${tok}`;   // /s/ 分享頁有標題和海報，貼到 LINE 會出現預覽卡
  if ($("#share-on")) $("#share-on").onclick = async () => {
    const { token } = await api(`/api/lists/${id}/share`, { method: "POST" });
    await copyText(shareUrl(token), "公開連結已複製，可以貼到 LINE 或 IG");
    viewListDetail(id);
  };
  if ($("#share-copy")) $("#share-copy").onclick = () => copyText(shareUrl(l.share_token), "公開連結已複製");
  if ($("#share-off")) $("#share-off").onclick = async () => { await api(`/api/lists/${id}/share`, { method: "DELETE" }); toast("已停止分享，舊連結失效"); viewListDetail(id); };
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
  const [sum, all, orders, alerts, prefRes, quizMeta] = await Promise.all([api("/api/summary"), api("/api/search"), api("/api/orders"),
    api("/api/alerts"), api("/api/me/prefs"), api("/api/quiz/genres")]);
  const prefs = prefRes.prefs && {
    labels: quizMeta.genres.filter((g) => prefRes.prefs.genres.includes(g.code)).map((g) => g.label),
    kindLabel: (quizMeta.kinds.find((k) => k.code === prefRes.prefs.kind) || {}).label || "都可以",
  };
  const refLink = `${location.origin}/#/join?ref=${state.me.referral_code}`;
  const me = state.me;
  const byStatus = (s) => all.filter((t) => t.my_status === s);
  view.innerHTML = `
    <div class="row" style="margin-bottom:24px">
      <span class="avatar" style="width:64px;height:64px;font-size:2rem">${esc(me.avatar)}</span>
      <div><h1 style="margin:0">${esc(me.display_name)} ${me.plan === "pro" ? `<span class="pro-badge">PRO</span>` : ""}</h1>
        <div class="muted small">@${esc(me.username)}${me.plan === "pro" ? ` · Pro 有效至 ${me.pro_until.slice(0, 10)}` : ""}
          · <a class="link" href="#/u/${encodeURIComponent(me.username)}">看我的公開頁</a></div></div>
    </div>

    ${alerts.length ? `<section class="section panel alert-panel">
      <h2>⏳ 快下架了</h2>
      ${alerts.map((a) => `<div class="row" style="margin:6px 0"><span class="post-title" data-title="${a.title_id}">《${esc(a.title)}》</span>
        <span class="small">${esc(a.platform_name)} ${a.leaving_on} 下架</span></div>`).join("")}
      <p class="small muted">${me.email ? "我們也會寄 Email 提醒你。" : "到下方「帳號安全」綁定 Email，就能收到下架提醒信。"}</p>
    </section>` : ""}

    <section class="section panel">
      <div class="row"><h2 style="margin:0">🎯 我的影劇喜好</h2><span class="spacer"></span>
        <a class="btn sm primary" href="#/quiz">${prefs ? "重新選擇／看推薦" : "填喜好選表"}</a></div>
      <p class="small muted" style="margin-top:8px">${prefs ? `你喜歡：${esc(prefs.labels.join("、"))}（${esc(prefs.kindLabel)}）` : "還沒填過。選幾個喜歡的類型，幫你找出最適合的串流平台。"}</p>
    </section>

    <section class="section panel referral">
      <h2>🎁 邀請好友，一起送 Pro</h2>
      <p class="muted small">好友用你的邀請碼註冊，你們<b>各得 ${me.referral_days} 天 Pro</b>。已經邀請 <b>${me.referrals}</b> 位好友，
        你已領 <b>${me.referral_rewarded}／${me.referral_cap}</b> 次獎勵。</p>
      ${me.referral_rewarded >= me.referral_cap ? `<p class="small">🎉 你的邀請獎勵已經領滿 ${me.referral_cap} 次了。之後好友用你的邀請碼註冊，好友本人還是會拿到 ${me.referral_days} 天 Pro。</p>` : ""}
      <div class="row">
        <span class="ref-code">${esc(me.referral_code)}</span>
        <button class="btn sm primary" id="ref-copy">複製邀請連結</button>
        <button class="btn sm ghost" id="ref-code-copy">只複製邀請碼</button>
      </div>
    </section>

    <section class="section panel">
      <h2>我訂閱的平台</h2>
      <p class="muted small">設定後，搜尋結果會標示「✓ 已訂閱」，一眼看出哪些片現在就能看。</p>
      <div class="plat-pick">
        ${state.platforms.filter((p) => p.code !== "cinema").map((p) => `<span class="chip ${me.platforms.includes(p.code) ? "on" : ""}" data-pp="${p.code}">${esc(p.name)} <span class="small">$${p.price}/月</span></span>`).join("")}
      </div>
      <p class="small muted" style="margin-top:10px">目前每月串流支出：<b style="color:var(--text)">$${state.platforms.filter((p) => me.platforms.includes(p.code)).reduce((s, p) => s + p.price, 0)}</b></p>
    </section>

    <section class="section panel">
      <h2>帳號安全</h2>
      <div class="two-col even security">
        <form id="email-form">
          <h3>Email</h3>
          <p class="muted small">${me.email ? "忘記密碼時，重設連結會寄到這個信箱。" : "⚠️ 還沒綁定 Email：忘記密碼時將無法自己重設，建議現在補上。"}</p>
          <div class="row"><input class="input" name="email" type="email" maxlength="254" value="${esc(me.email || "")}" placeholder="you@example.com" required autocomplete="email" style="flex:1">
          <button class="btn sm primary">${me.email ? "更新" : "綁定"}</button></div>
          <p id="email-err" class="small err"></p>
        </form>
        <form id="pw-form">
          <h3>修改密碼</h3>
          ${pwField("current", "目前的密碼", "current-password")}
          ${pwField("new", "新密碼（至少 8 碼）", "new-password", 'minlength="8"')}
          <p id="pw-err" class="small err"></p>
          <button class="btn sm primary">更新密碼</button>
          <p class="muted small">更新後，其他裝置會被登出。</p>
        </form>
      </div>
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
            ${orders.map((o) => `<tr><td><a class="link" href="#/orders/${esc(o.order_no)}">${esc(o.order_no)}</a></td><td>${esc(o.plan_name)}</td><td>$${o.amount}</td><td>${orderStatus(o)}</td><td>${(o.paid_at || o.created_at).slice(0, 10)}</td></tr>`).join("")}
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
  $("#email-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/me/email", { method: "PUT", body: { email: e.target.email.value } });
      await loadMe();
      toast("Email 已更新");
      viewMe();
    } catch (err) { $("#email-err").textContent = err.message; }
  };
  $("#pw-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api("/api/me/password", { method: "POST", body: { current: f.current.value, new: f.new.value } });
      f.reset();
      $("#pw-err").textContent = "";
      toast("密碼已更新");
    } catch (err) { $("#pw-err").textContent = err.message; }
  };
  $("#ref-copy").onclick = () => copyText(refLink, "邀請連結已複製");
  $("#ref-code-copy").onclick = () => copyText(state.me.referral_code, "邀請碼已複製");
  drawWrap($("#wrap"), sum);
  $("#dl").onclick = () => {
    const a = document.createElement("a");
    a.download = `CineLoop-${sum.year}-觀影總結.png`;
    a.href = $("#wrap").toDataURL("image/png");
    a.click();
  };
}
function orderStatus(o) {
  if (o.status === "refunded") return "↩️ 已退款";
  if (o.refund_status === "requested") return "⏳ 退款審核中";
  if (o.refund_status === "rejected") return "✅ 已付款（退款未通過）";
  return o.status === "paid" ? "✅ 已付款" : "待付款";
}
function invoicePeriod(iso) {
  const d = new Date(iso);
  const m = d.getMonth() + 1, a = m % 2 ? m : m - 1;   // 統一發票兩個月一期
  return `${d.getFullYear() - 1911}年${String(a).padStart(2, "0")}-${String(a + 1).padStart(2, "0")}月`;
}

/* ---------------- 頁面：訂單明細＋電子發票＋退款 ---------------- */
async function viewOrder(no) {
  if (!state.me) return loginWall("請先登入");
  let o;
  try { o = await api(`/api/orders/${encodeURIComponent(no)}`); }
  catch (err) { view.innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  let refundHtml;
  if (o.status === "refunded") refundHtml = `<p>✅ 已退款完成，這筆訂單給的 Pro 天數已扣回。</p>`;
  else if (o.refund_status === "requested") refundHtml = `<p>⏳ 已送出退款申請（${fmtDate(o.refund_at)}），客服審核中。</p><p class="small muted">原因：${esc(o.refund_reason)}</p>`;
  else if (o.refund_status === "rejected") refundHtml = `<p>退款申請未通過。如有疑問請聯絡客服。</p>`;
  else if (o.can_refund) refundHtml = `
    <p class="small muted">付款後 7 天內可以申請退款（截止：${fmtDate(o.refund_deadline)}）。審核通過後原路退回，並扣回 Pro 天數。</p>
    <form id="refund-form">
      <label class="field">退款原因<textarea class="input" name="reason" rows="2" maxlength="200" required placeholder="例如：不小心買成年方案"></textarea></label>
      <p id="refund-err" class="small err"></p>
      <button class="btn">申請退款</button>
    </form>`;
  else refundHtml = `<p class="muted small">${o.status === "paid" ? "已超過 7 天退款期限。" : "訂單尚未付款。"}</p>`;
  refundHtml += `<p class="small muted">詳見<a class="link" href="#/legal/refund">退款政策</a>。</p>`;
  view.innerHTML = `
    <a href="#/me" class="muted small">← 我的</a>
    <h1 style="margin-top:8px">訂單明細</h1>
    <div class="two-col">
      <div>
        <section class="panel" style="margin-bottom:18px">
          <div class="row"><b>訂單編號 ${esc(o.order_no)}</b><span class="spacer"></span><span class="chip">${orderStatus(o)}</span></div>
          <table class="tbl" style="margin-top:12px">
            <tr><td>商品</td><td>${esc(o.plan_name)}（${o.days} 天）</td></tr>
            <tr><td>原價</td><td>${money(o.original_amount || o.amount)}</td></tr>
            ${o.discount ? `<tr><td>優惠折抵</td><td style="color:var(--ok)">− ${money(o.discount)}${o.coupon ? `（${esc(o.coupon)}）` : ""}</td></tr>` : ""}
            <tr><td><b>實付金額</b></td><td><b>${money(o.amount)}</b></td></tr>
            <tr><td>建立時間</td><td>${fmtDate(o.created_at)}</td></tr>
            <tr><td>付款時間</td><td>${fmtDate(o.paid_at)}</td></tr>
            <tr><td>交易序號</td><td>${esc(o.payment_ref || "—")}</td></tr>
          </table>
        </section>
        <section class="panel"><h2>退款</h2>${refundHtml}</section>
      </div>
      <aside class="side">
        ${o.invoice_no ? `
        <div class="invoice">
          <div class="inv-title">電子發票證明聯</div>
          <div class="inv-period">${invoicePeriod(o.paid_at)}</div>
          <div class="inv-no">${esc(o.invoice_no)}</div>
          <div class="small">${fmtDate(o.paid_at)}</div>
          <div class="row small"><span>總計 ${money(o.amount)}</span><span class="spacer"></span><span>（含稅 ${money(o.tax)}）</span></div>
          <div class="small">賣方：CineLoop 影聚（示範）</div>
          <div class="small">買方：${esc(o.buyer.display_name)}</div>
          <div class="inv-barcode" aria-hidden="true"></div>
          <div class="small muted" style="margin-top:8px">⚠️ 課程示範用，非真實統一發票</div>
        </div>` : `<div class="panel muted small">付款完成後會開立電子發票。</div>`}
      </aside>
    </div>`;
  if ($("#refund-form")) $("#refund-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/orders/${encodeURIComponent(no)}/refund`, { method: "POST", body: { reason: e.target.reason.value } });
      toast("已送出退款申請");
      viewOrder(no);
    } catch (err) { $("#refund-err").textContent = err.message; }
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
async function checkout(planCode, coupon = "") {
  let o;
  try { o = await api("/api/orders", { method: "POST", body: { plan: planCode, coupon: coupon || null } }); }
  catch (err) { toast(err.message); if (coupon) return checkout(planCode); return; }
  openModal(`
    <h2>結帳</h2>
    <div class="panel" style="margin-bottom:14px">
      <div class="row"><span>${esc(o.plan_name)}</span><span class="spacer"></span>${o.discount ? `<s class="muted">NT$ ${o.original_amount}</s>&nbsp;` : ""}<b>NT$ ${o.amount}</b></div>
      ${o.coupon ? `<div class="small" style="color:var(--ok);font-weight:700">🎟️ ${esc(o.coupon.code)}：${esc(o.coupon.description)}（−NT$ ${o.discount}）</div>` : ""}
      <div class="small muted">訂單編號 ${esc(o.order_no)}</div>
    </div>
    <form id="coupon-form" class="row" style="margin-bottom:4px">
      <input class="input" name="code" placeholder="優惠碼（例如 WELCOME50）" maxlength="30" style="flex:1;text-transform:uppercase" value="${esc(o.coupon?.code || "")}">
      <button class="btn sm">${o.coupon ? "更換" : "套用"}</button>
    </form>
    <p id="coupon-err" class="small err"></p>
    <p class="small" style="color:var(--warn)">⚠️ 這是模擬金流，請勿輸入真實卡號。測試卡號：4242 4242 4242 4242（成功）、4000 0000 0000 0000（失敗）。</p>
    <form id="pay">
      <label class="field">信用卡號<input class="input" name="card" inputmode="numeric" value="4242 4242 4242 4242" required></label>
      <div class="row"><label class="field" style="flex:1">到期日<input class="input" value="12/30"></label><label class="field" style="flex:1">CVC<input class="input" value="123"></label></div>
      <p id="pay-err" class="small" style="color:var(--danger)"></p>
      <button class="btn primary" style="width:100%">確認付款 NT$ ${o.amount}</button>
      <p class="small muted" style="text-align:center;margin-top:8px">付款即表示你同意<a class="link" href="#/legal/terms">服務條款</a>與<a class="link" href="#/legal/refund">退款政策</a></p>
    </form>`, true);
  $("#coupon-form").onsubmit = async (e) => {
    e.preventDefault();
    const code = e.target.code.value.trim();
    if (!code) return;
    try {
      await api(`/api/coupons/check?code=${encodeURIComponent(code)}&plan=${planCode}`);
      checkout(planCode, code);   // 用優惠碼重新建立訂單
    } catch (err) { $("#coupon-err").textContent = err.message; }
  };
  $("#pay").onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector("button");
    btn.disabled = true;
    try {
      const r = await api(`/api/orders/${o.order_no}/pay`, { method: "POST", body: { card: e.target.card.value } });
      await loadMe();
      openModal(`<div style="text-align:center"><div style="font-size:3rem">🎉</div><h2>付款成功！</h2>
        <p class="muted">交易序號 ${esc(r.payment_ref)}<br>電子發票 ${esc(r.invoice_no)}<br>Pro 有效至 ${r.pro_until.slice(0, 10)}</p>
        <div class="row" style="justify-content:center"><a class="btn" href="#/orders/${esc(o.order_no)}">看訂單明細</a>
        <button class="btn primary" data-close>開始使用 Pro</button></div></div>`, true);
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
  const maxRev = Math.max(1, ...s.daily.map((d) => d.revenue));
  view.innerHTML = `
    <div class="row" style="margin-bottom:16px"><h1 style="margin:0">管理員後台</h1><span class="spacer"></span>
      <button class="btn sm ghost" id="admin-out">登出後台</button></div>
    <div class="badges" style="grid-template-columns:repeat(auto-fill,minmax(150px,1fr));margin-bottom:24px">
      ${stat(s.users, "會員數")}${stat(s.pro_users, "Pro 會員")}${stat("$" + s.revenue, "訂閱營收")}
      ${stat(s.paid_orders, "已付款訂單")}${stat(s.pending_orders, "待付款訂單")}${stat(s.reviews, "短評數")}${stat(s.lists, "片單數")}
      ${stat("$" + s.arpu, "ARPU（每位會員平均營收）")}${stat(s.ratings, "評分數")}${stat(s.referrals, "推薦註冊數")}
    </div>
    <div class="two-col even" style="margin-bottom:24px">
      <section class="panel"><h2>轉換漏斗</h2>
        <p class="small muted">從註冊到付費，每一步還留下多少人</p>
        ${s.funnel.map((f) => `<div class="small" style="margin:8px 0"><b>${esc(f.step)}</b> <span class="muted">${f.n} 人
          ${s.funnel[0].n ? `（${Math.round((f.n / s.funnel[0].n) * 100)}%）` : ""}</span>
          <div class="bar"><i style="width:${s.funnel[0].n ? (f.n / s.funnel[0].n) * 100 : 0}%"></i></div></div>`).join("")}
      </section>
      <section class="panel"><h2>優惠碼成效</h2>
        <div style="overflow-x:auto"><table class="tbl"><tr><th>代碼</th><th>使用</th><th>折扣總額</th><th>帶來營收</th></tr>
          ${s.coupon_stats.map((c) => `<tr style="${c.active ? "" : "opacity:.5"}"><td><b>${esc(c.code)}</b></td>
            <td>${c.used}${c.max_uses ? ` / ${c.max_uses}` : ""}</td><td>${money(c.discount_total)}</td><td>${money(c.revenue)}</td></tr>`).join("")}
        </table></div>
        <h3 style="margin-top:16px">推薦排行</h3>
        ${s.top_referrers.length ? `<table class="tbl">${s.top_referrers.map((r) => `<tr><td>@${esc(r.username)}</td><td>${esc(r.display_name)}</td><td>${r.n} 人</td></tr>`).join("")}</table>`
          : `<p class="muted small">還沒有人透過邀請碼註冊</p>`}
      </section>
    </div>
    <div class="two-col even" style="margin-bottom:24px">
      <section class="panel"><h2>CPA 導流點擊</h2>
        ${s.clicks_by_platform.map((c) => `<div class="small" style="margin:6px 0">${esc(c.name)} <span class="muted">${c.n}</span><div class="bar"><i style="width:${(c.n / maxClick) * 100}%"></i></div></div>`).join("")}
      </section>
      <section class="panel"><h2>最多人追的作品</h2>
        <table class="tbl">${s.top_titles.map((t) => `<tr><td>${esc(t.title)}</td><td>${t.n} 人</td></tr>`).join("")}</table>
      </section>
    </div>
    <section class="panel" style="margin-bottom:24px">
      <div class="row"><h2 style="margin:0">最近 30 天營收</h2><span class="spacer"></span>
        <a class="btn sm" href="/api/admin/orders.csv" download>⬇ 匯出訂單 CSV</a></div>
      <p class="small muted">每根柱子是一天的營收，滑鼠移上去看數字。已退款 ${s.refunded.n} 筆（${money(s.refunded.total)}）· 優惠折抵共 ${money(s.discount_total)} · 透過邀請碼註冊 ${s.referrals} 人</p>
      <div class="rev-chart" role="img" aria-label="最近 30 天每日營收長條圖">
        ${s.daily.map((d, i) => `<div class="rev-col" title="${d.date}：營收 ${money(d.revenue)}，${d.orders} 筆訂單，${d.signups} 位新會員">
          <i style="height:${(d.revenue / maxRev) * 100}%"></i><span>${i % 5 === 4 ? d.date.slice(5).replace("-", "/") : ""}</span></div>`).join("")}
      </div>
    </section>
    <div class="two-col even" style="margin-bottom:24px">
      <section class="panel"><h2>退款申請</h2>
        ${s.refund_requests.length ? s.refund_requests.map((r) => `
          <div class="comment"><b>${esc(r.order_no)}</b> · @${esc(r.username)} · ${money(r.amount)}
            <div class="small">原因：${esc(r.refund_reason)}</div>
            <div class="row" style="margin-top:6px"><button class="btn sm primary" data-refund="${esc(r.order_no)}" data-ok="1">同意退款</button>
            <button class="btn sm ghost" data-refund="${esc(r.order_no)}" data-ok="0">駁回</button></div></div>`).join("")
          : `<p class="muted small">目前沒有待審核的退款</p>`}
      </section>
      <section class="panel"><h2>優惠碼</h2>
        <div style="overflow-x:auto"><table class="tbl"><tr><th>代碼</th><th>內容</th><th>已用</th><th></th></tr>
          ${s.coupons.map((c) => `<tr style="${c.active ? "" : "opacity:.5"}"><td><b>${esc(c.code)}</b></td>
            <td class="small">${esc(c.description)}<br>${c.kind === "percent" ? `${c.value}% off` : `折 NT$${c.value}`}${c.first_order_only ? "・限首購" : ""}${c.expires_at ? `・${c.expires_at.slice(0, 10)} 到期` : ""}</td>
            <td>${c.used}${c.max_uses ? ` / ${c.max_uses}` : ""}</td>
            <td><button class="btn sm ghost" data-coupon="${esc(c.code)}">${c.active ? "停用" : "啟用"}</button></td></tr>`).join("")}
        </table></div>
        <form id="coupon-new" style="margin-top:14px">
          <div class="row"><input class="input" name="code" placeholder="代碼，如 XMAS20" required maxlength="20" style="flex:1;min-width:120px;text-transform:uppercase">
            <select class="input" name="kind" style="width:auto"><option value="percent">打折 %</option><option value="amount">折抵 NT$</option></select>
            <input class="input" name="value" type="number" min="1" max="10000" placeholder="數值" required style="width:90px"></div>
          <div class="row" style="margin-top:8px"><input class="input" name="description" placeholder="說明，如 聖誕節 8 折" required maxlength="60" style="flex:1;min-width:140px">
            <input class="input" name="max_uses" type="number" min="1" placeholder="次數上限" style="width:110px"></div>
          <div class="row" style="margin-top:8px"><label class="small">到期日 <input class="input" type="date" name="expires_at" style="width:auto"></label>
            <label class="small"><input type="checkbox" name="first_order_only"> 限首購</label><span class="spacer"></span><button class="btn sm primary">新增優惠碼</button></div>
          <p id="coupon-new-err" class="small err"></p>
        </form>
      </section>
    </div>
    <section class="panel" style="margin-bottom:24px;overflow-x:auto"><h2>最近訂單</h2>
      <table class="tbl"><tr><th>訂單編號</th><th>會員</th><th>方案</th><th>金額</th><th>狀態</th><th>時間</th></tr>
      ${s.recent_orders.map((o) => `<tr><td>${esc(o.order_no)}</td><td>@${esc(o.username)}</td><td>${esc(o.plan)}</td><td>$${o.amount}</td><td>${o.status === "paid" ? "✅ 已付款" : o.status === "refunded" ? "↩️ 已退款" : "待付款"}</td><td>${o.created_at.slice(0, 16).replace("T", " ")}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">尚無訂單</td></tr>`}
      </table></section>
    <section class="panel" style="overflow-x:auto"><h2>最新會員</h2>
      <table class="tbl"><tr><th>帳號</th><th>暱稱</th><th>方案</th><th>註冊時間</th></tr>
      ${s.recent_users.map((u) => `<tr><td>@${esc(u.username)}</td><td>${esc(u.display_name)}</td><td>${u.plan === "pro" ? "Pro" : "免費"}</td><td>${u.created_at.slice(0, 10)}</td></tr>`).join("")}
      </table></section>`;
  $("#admin-out").onclick = async () => { await api("/api/admin/logout", { method: "POST" }); viewAdmin(); };
  $$("[data-refund]").forEach((b) => (b.onclick = async () => {
    const ok = b.dataset.ok === "1";
    if (!confirm(ok ? `確定同意 ${b.dataset.refund} 的退款？會扣回會員的 Pro 天數。` : `確定駁回 ${b.dataset.refund} 的退款申請？`)) return;
    await api(`/api/admin/refunds/${b.dataset.refund}`, { method: "POST", body: { approve: ok } });
    toast(ok ? "已同意退款" : "已駁回");
    viewAdmin();
  }));
  $$("[data-coupon]").forEach((b) => (b.onclick = async () => { await api(`/api/admin/coupons/${b.dataset.coupon}/toggle`, { method: "POST" }); viewAdmin(); }));
  $("#coupon-new").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api("/api/admin/coupons", { method: "POST", body: {
        code: f.code.value, kind: f.kind.value, value: +f.value.value, description: f.description.value,
        max_uses: f.max_uses.value ? +f.max_uses.value : null, first_order_only: f.first_order_only.checked,
        expires_at: f.expires_at.value ? f.expires_at.value + "T23:59:59" : null } });
      toast("已新增優惠碼");
      viewAdmin();
    } catch (err) { $("#coupon-new-err").textContent = err.message; }
  };
}

/* ---------------- 頁面：公開分享的片單（不用登入） ---------------- */
async function viewShared(token) {
  let l;
  try { l = await api(`/api/shared/${encodeURIComponent(token)}`); }
  catch (err) { view.innerHTML = `<div class="empty"><div style="font-size:3rem">🔗</div><p>${esc(err.message)}</p></div>`; return; }
  view.innerHTML = `
    <div class="shared-head panel">
      <span class="tag">公開片單</span>
      <h1 style="margin:10px 0 6px">${esc(l.name)}</h1>
      <div class="row">${l.members.map((m) => `<a class="avatar" href="#/u/${encodeURIComponent(m.username)}" title="${esc(m.display_name)}">${esc(m.avatar)}</a>`).join("")}
        <span class="muted small">${l.members.map((m) => esc(m.display_name)).join("、")} 一起編的片單</span></div>
      ${l.watch_date ? `<p style="margin:10px 0 0"><b>🍿 約好 ${fmtDate(l.watch_date)} 一起看</b></p>` : ""}
      ${state.me ? "" : `<p class="small" style="margin:12px 0 0">想和朋友一起編片單？<a href="#" class="link" id="shared-join">免費註冊 CineLoop</a></p>`}
    </div>
    <div class="section" style="margin-top:24px">${grid(l.items, "這個片單還是空的")}</div>`;
  if ($("#shared-join")) $("#shared-join").onclick = (e) => { e.preventDefault(); openAuth("register"); };
}

/* ---------------- 頁面：個人公開頁 ---------------- */
async function viewProfile(username) {
  let p;
  try { p = await api(`/api/profile/${encodeURIComponent(username)}`); }
  catch (err) { view.innerHTML = `<div class="empty">${esc(err.message)}</div>`; return; }
  const by = (s) => p.titles.filter((t) => t.their_status === s);
  view.innerHTML = `
    <div class="profile-head panel">
      <span class="avatar" style="width:72px;height:72px;font-size:2.2rem">${esc(p.user.avatar)}</span>
      <div style="flex:1;min-width:0">
        <h1 style="margin:0">${esc(p.user.display_name)} ${p.is_pro ? `<span class="pro-badge">PRO</span>` : ""}</h1>
        <div class="muted small">@${esc(p.user.username)} · ${p.joined} 加入 · ${p.followers} 位粉絲 · 追蹤 ${p.following_count} 人</div>
        <div class="row" style="margin-top:8px">
          <span class="chip">追劇中 ${by("watching").length}</span><span class="chip">已完食 ${by("done").length}</span>
          <span class="chip">短評 ${p.reviews.length}</span>
        </div>
      </div>
      ${p.is_me ? `<a class="btn sm" href="#/me">編輯我的資料</a>`
        : state.me ? `<button class="btn sm ${p.i_follow ? "" : "primary"}" id="pf-follow">${p.i_follow ? "已追蹤" : "追蹤"}</button>` : ""}
    </div>
    ${p.badges.length ? `<section class="section"><h2>徽章</h2><div class="badges">${p.badges.map((b) => `<div class="badge"><div class="icon">${b.icon}</div><b>${esc(b.name)}</b></div>`).join("")}</div></section>` : ""}
    ${["watching", "want", "done"].map((s) => by(s).length ? `
      <section class="section"><div class="section-head"><h2>${STATUS[s]}</h2><span class="muted small">${by(s).length} 部</span></div>${grid(by(s))}</section>` : "").join("")}
    <section class="section"><h2>短評</h2>
      <div class="feed">${p.reviews.map((r) => `
        <div class="post"><div class="post-main">
          <div class="post-head">評 <span class="post-title" data-title="${r.title_id}">《${esc(r.title)}》</span> <span class="time">${timeAgo(r.created_at)}</span></div>
          ${r.spoiler ? `<div class="review-body spoiler"><span class="spoiler-text">${esc(r.body)}</span></div>` : `<div class="review-body">${esc(r.body)}</div>`}
        </div></div>`).join("") || `<p class="muted small">還沒有短評</p>`}</div>
    </section>`;
  if ($("#pf-follow")) $("#pf-follow").onclick = async () => { await api(`/api/users/${p.user.username}/follow`, { method: "POST" }); viewProfile(username); };
}

/* ---------------- 頁面：最省訂閱組合 ---------------- */
async function viewSave(params = new URLSearchParams()) {
  if (!state.me) return loginWall("登入後，把想看的片標成「準備開追」，我們幫你算出最省錢的訂閱組合");
  const listId = params.get("list") || "", budget = params.get("budget") || "";
  const qs = new URLSearchParams();
  if (listId) qs.set("list_id", listId);
  if (budget !== "") qs.set("budget", budget);
  const r = await api("/api/savings?" + qs);
  const go = (patch) => {
    const p = new URLSearchParams({ list: listId, budget, ...patch });
    [...p.keys()].forEach((k) => !p.get(k) && p.delete(k));
    location.hash = "#/save" + (p.toString() ? "?" + p : "");
  };
  const sourceName = r.source.name ? `片單「${esc(r.source.name)}」` : "「準備開追／追劇中」";
  const picker = `
    <div class="panel save-picker">
      <div class="row">
        <label class="small">要算哪些片？
          <select class="input" id="save-src" style="width:auto;margin-left:6px">
            <option value="">我的追劇清單（準備開追＋追劇中）</option>
            ${r.lists.map((l) => `<option value="${l.id}" ${String(l.id) === listId ? "selected" : ""}>片單：${esc(l.name)}（${l.items} 部）</option>`).join("")}
          </select>
        </label>
        <form id="budget-form" class="row">
          <label class="small">每月預算上限（選填）<input class="input" name="budget" type="number" min="0" max="100000" value="${esc(budget)}" placeholder="例如 400" style="width:120px;margin-left:6px"></label>
          <button class="btn sm">算算看</button>
        </form>
      </div>
    </div>`;
  const wire = () => {
    $("#save-src").onchange = (e) => go({ list: e.target.value });
    $("#budget-form").onsubmit = (e) => { e.preventDefault(); go({ budget: e.target.budget.value }); };
  };
  if (!r.titles) {
    view.innerHTML = `<h1>最省訂閱組合</h1>${picker}<div class="empty"><div style="font-size:3rem">💸</div>
      <p>${listId ? "這份片單還是空的，先加幾部想看的片。" : "先把想看的作品標成「準備開追」或「追劇中」，<br>我們會算出要訂哪幾個平台最便宜、又能全部看完。"}</p>
      <a class="btn primary" href="${listId ? `#/lists/${esc(listId)}` : "#/search"}">${listId ? "回片單" : "去找片"}</a></div>`;
    return wire();
  }
  const covered = r.how.length;
  const verdict = r.current_missing
    ? `你現在的訂閱有 <b>${r.current_missing} 部</b>想看的片看不到。照下面的組合，每月 <b>${money(r.best_cost)}</b> 就能全部看完。`
    : r.save > 0
      ? `照下面的組合，每月可以省下 <b class="save-num">${money(r.save)}</b>（一年省 ${money(r.save * 12)}）`
      : `你現在的訂閱已經是最省的組合了 👍`;
  const rot = r.rotation;
  const b = r.budget;
  view.innerHTML = `
    <h1>最省訂閱組合</h1>
    <p class="muted">根據${sourceName}的 ${r.titles} 部作品，試遍所有平台組合，找出每月花費最少、又能看完的方案。</p>
    ${picker}
    <div class="save-hero panel">
      <div class="save-compare">
        <div><div class="muted small">現在每月</div><div class="price">${money(r.current_cost)}</div></div>
        <div class="arrow">→</div>
        <div><div class="muted small">最省組合每月</div><div class="price">${money(r.best_cost)}</div></div>
      </div>
      <p style="margin:12px 0 0">${verdict}</p>
    </div>
    ${b ? `
    <div class="panel budget-card">
      <h2>🎯 每月預算 ${money(b.limit)}：最多可以看 ${b.count}／${b.of} 部</h2>
      <p>${b.platforms.length ? `訂 <b>${b.platforms.map((p) => `${esc(p.name)}（${money(p.price)}）`).join("＋")}</b>` : "不訂任何平台"}${b.rented.length ? `，再租 ${b.rented.map((x) => `《${esc(x.title)}》${money(x.price)}`).join("、")}` : ""}，每月共 <b>${money(b.cost)}</b>。</p>
      ${b.missing.length ? `<p class="small muted">預算內看不到：${b.missing.map((t) => `《${esc(t)}》`).join("、")}。可以等下個月再訂，或參考下面的輪流訂閱。</p>` : `<p class="small">預算內就能全部看完 👍</p>`}
    </div>` : ""}
    <div class="two-col even" style="margin-top:24px">
      <section class="panel">
        <h2>建議訂閱</h2>
        ${r.best_platforms.length ? r.best_platforms.map((p) => `
          <div class="avail" style="border-color:${p.color}"><span class="name">${esc(p.name)}</span>
            <span class="muted small">${money(p.price)}/月</span><span class="spacer"></span>
            ${p.owned ? `<span class="plat included">✓ 已訂閱</span>` : `<span class="plat rent">新訂閱</span>`}</div>`).join("")
          : `<p class="muted">不用訂任何平台，用租的最划算。</p>`}
        ${r.cancel.length ? `<p class="small" style="margin-top:12px">💡 可以退訂：<b>${r.cancel.map(esc).join("、")}</b>（你想看的片不需要它）</p>` : ""}
        ${r.rent_cost ? `<p class="small">另外單次租借共 ${money(r.rent_cost)}，比多訂一個平台划算。</p>` : ""}
        <a class="btn sm" href="#/me" style="margin-top:10px">更新我訂閱的平台</a>
      </section>
      <section class="panel">
        <h2>每部片在哪看</h2>
        <table class="tbl">${r.how.map((h) => `<tr><td><span class="post-title" data-title="${h.title_id}">${esc(h.title)}</span></td>
          <td>${esc(h.platform_name)}</td><td>${h.kind === "rent" ? `租借 ${money(h.price)}` : "訂閱內含"}</td></tr>`).join("")}</table>
        ${r.cinema_only.length ? `<p class="small muted" style="margin-top:12px">🎬 院線上映中（不計入）：${r.cinema_only.map((t) => `<span class="post-title" data-title="${t.id}">${esc(t.title)}</span>`).join("、")}</p>` : ""}
        ${r.unavailable.length ? `<p class="small muted">目前沒有平台上架：${r.unavailable.map((t) => esc(t.title)).join("、")}</p>` : ""}
        <p class="small muted">共 ${covered} 部可在串流平台看。價格為各平台公告月費，以實際為準。</p>
      </section>
    </div>
    ${rot.months.length > 1 ? `
    <section class="panel rotation-card" style="margin-top:24px">
      <h2>🔄 輪流訂閱：一個月只訂一個平台</h2>
      <p class="muted small">串流平台都是按月訂、隨時可以取消。一次只訂一家、看完再換下一家，就不用同時付好幾家的月費。</p>
      <ol class="rotation">${rot.months.map((m) => `
        <li><b>第 ${m.month} 個月：${esc(m.name)}</b> <span class="muted small">${money(m.price)}</span>
          <div class="small muted">看 ${m.titles.map((t) => `《${esc(t)}》`).join("、")}</div></li>`).join("")}</ol>
      <p>輪流訂總共 <b>${money(rot.rotation_cost)}</b>；如果 ${rot.months.length} 個平台同時訂 ${rot.months.length} 個月，要 ${money(rot.together_cost)}，
        <b class="save-num">可以省 ${money(rot.saved)}</b>。</p>
    </section>` : ""}`;
  wire();
}

/* ---------------- 台灣上架平台（TMDB watch providers，資料來自 JustWatch） ---------------- */
function providersNote(p) {
  if (!p) return "";
  const other = [...new Set([...(p.rent || []), ...(p.buy || [])])];
  const link = typeof p.link === "string" && p.link.startsWith("https://www.themoviedb.org/") ? p.link : "";
  if (!other.length && !link && !(p.flatrate || []).length) return "";
  return `<p class="small muted providers-note">
    ${other.length ? `也可以租借或購買：${other.map(esc).join("、")}<br>` : ""}
    台灣上架資料來源：${link ? `<a class="link" href="${esc(link)}" target="_blank" rel="noopener">JustWatch（經由 TMDB）</a>` : "JustWatch（經由 TMDB）"}，實際以各平台為準。</p>`;
}

/* ---------------- 服務條款／隱私權政策／退款政策 ---------------- */
const LEGAL = {
  terms: ["服務條款", `
    <p>歡迎使用 CineLoop 影聚（以下稱「本服務」）。註冊或使用本服務，即表示你同意以下條款。本服務為大學課程專題作品。</p>
    <h2>一、帳號</h2><p>請提供正確資料並妥善保管密碼，帳號不得轉讓。發現帳號被盜用，請立即修改密碼並通知我們。</p>
    <h2>二、使用規範</h2><p>不得發表違法、侵權、騷擾、仇恨或含有惡意程式的內容；短評有劇透請勾選「含劇透」。違反規範的內容我們可以移除，情節重大者停權。</p>
    <h2>三、付費服務</h2><p>Pro 會員依方案期間提供進階功能，到期後自動恢復免費版。價格以結帳頁顯示為準；本網站的付款為<b>模擬金流</b>，不會實際扣款。退款依<a class="link" href="#/legal/refund">退款政策</a>辦理。</p>
    <h2>四、邀請獎勵與優惠碼</h2><p>好友用你的邀請碼註冊，雙方各得 7 天 Pro；每位邀請人<b>最多領 10 次</b>獎勵。以不正當方式（例如大量建立假帳號）取得的獎勵或折扣，我們有權取消。優惠碼依各自的使用條件（限首購、使用次數、到期日）辦理。</p>
    <h2>五、第三方資料</h2><p>海報、劇照與作品資料來自 TMDB；台灣串流上架資料來自 JustWatch（經由 TMDB）。上架與價格可能隨時變動，請以各平台公告為準。平台推薦測驗的結果是依本站整理的參考資料計算，不代表各平台官方說法。</p>
    <h2>六、免責與修改</h2><p>本服務依現況提供，我們會盡力維持穩定，但不保證不中斷。條款修改時會在網站公告。</p>`],
  privacy: ["隱私權政策", `
    <h2>我們蒐集的資料</h2><ul>
      <li>帳號資料：帳號、暱稱、密碼（以 PBKDF2 雜湊儲存，我們看不到原始密碼）</li>
      <li>選填資料：Email（只用來寄重設密碼信與下架提醒）</li>
      <li>使用紀錄：追劇狀態、評分、短評、片單、平台推薦測驗的答案、訂單、導流點擊</li></ul>
    <h2>使用目的</h2><p>提供搜尋、推薦、社群與訂閱功能，以及統計分析與客服。我們<b>不會出售</b>你的個人資料。</p>
    <h2>公開範圍</h2><p>你的暱稱、頭像、追劇紀錄、徽章與短評會顯示在你的個人公開頁；片單只有成員看得到，除非成員產生公開分享連結。</p>
    <h2>Cookie 與瀏覽器儲存</h2><p>我們只使用維持登入所需的 Cookie（HttpOnly），以及私人展示模式的通行 Cookie（30 天）；沒登入時做的平台推薦測驗、深色模式設定只存在你自己的瀏覽器。本站不使用第三方廣告追蹤。</p>
    <h2>付款資料</h2><p>本站為模擬金流，不儲存任何信用卡號碼。</p>
    <h2>你的權利</h2><p>你可以在「我的」頁面修改 Email 與密碼，也可以要求查詢、更正或刪除你的資料。</p>`],
  refund: ["退款政策", `
    <ul>
      <li>Pro 方案付款後 <b>7 天內</b>，可以在「我的 → 訂單紀錄 → 訂單明細」申請退款，每筆訂單限申請一次。</li>
      <li>管理員審核通過後，款項原路退回，並<b>扣回這筆訂單給的 Pro 天數</b>；電子發票同時作廢。</li>
      <li>使用優惠碼的訂單，以實際付款金額退款，優惠碼不會返還。</li>
      <li>邀請好友獲得的免費 Pro 天數不適用退款。</li></ul>
    <p class="small muted">本站為課程示範專案，付款、退款與電子發票皆為模擬，不會產生真實金流。</p>`],
};
function viewLegal(kind) {
  const doc = LEGAL[kind];
  if (!doc) { view.innerHTML = `<div class="empty">找不到頁面</div>`; return; }
  view.innerHTML = `<div class="prose panel">
    <div class="row small legal-tabs">${Object.entries(LEGAL).map(([k, d]) => `<a class="chip ${k === kind ? "on" : ""}" href="#/legal/${k}">${d[0]}</a>`).join("")}</div>
    <h1>${doc[0]}</h1>${doc[1]}<p class="small muted">最後更新：2026 年 12 月</p></div>`;
}

function loginWall(msg) {
  view.innerHTML = `<div class="empty"><div style="font-size:3rem">🍿</div><p>${esc(msg)}</p><button class="btn primary" id="lw">登入／註冊</button></div>`;
  $("#lw").onclick = () => openAuth();
}

/* ---------------- 喜好選表：推薦適合的串流平台 ---------------- */
const QUIZ_SEEN_KEY = "cineloop-quiz-seen";
function quizSeen() { try { return localStorage.getItem(QUIZ_SEEN_KEY) === "1"; } catch { return true; } }
function markQuizSeen() { try { localStorage.setItem(QUIZ_SEEN_KEY, "1"); } catch { /* 無痕模式等情況，略過 */ } }

// 第一次進站時，邀請使用者花 30 秒填喜好選表（登入或未登入都會出現，只出現一次）
async function maybeOfferQuiz() {
  if (quizSeen()) return;
  const [path] = (location.hash.slice(1) || "/").split("?");
  if (path !== "/" && path !== "") return;
  if (state.me) {
    try { if ((await api("/api/me/prefs")).prefs) return markQuizSeen(); } catch { return; }
  }
  setTimeout(() => {
    if (!$("#modal").hidden) return;   // 已經開著其他視窗就不要打擾
    openModal(`
      <div class="quiz-intro">
        <div class="quiz-emoji">🎯</div>
        <h2>30 秒找到最適合你的串流平台</h2>
        <p class="muted">選幾個你喜歡的影劇類型，我們用片庫裡的真實作品幫你算出哪個平台最划算。不用登入也能玩。</p>
        <div class="row" style="justify-content:center;margin-top:16px">
          <a class="btn primary" href="#/quiz" id="quiz-go">開始選擇</a>
          <button class="btn ghost" data-close id="quiz-skip">先逛逛</button>
        </div>
      </div>`, true);
    markQuizSeen();
    $("#quiz-go").onclick = () => closeModal();
  }, 900);
}

async function viewQuiz() {
  markQuizSeen();
  const [{ genres, kinds }, saved] = await Promise.all([
    api("/api/quiz/genres"),
    state.me ? api("/api/me/prefs").catch(() => ({ prefs: null })) : Promise.resolve({ prefs: null }),
  ]);
  const picked = new Set(saved.prefs?.genres || []);
  let kind = saved.prefs?.kind || "any";
  view.innerHTML = `
    <section class="quiz-head">
      <h1>🎯 哪個串流平台最適合你？</h1>
      <p class="muted">選出你喜歡的影劇類型（可以複選），我們會依照片庫裡每個平台的作品，幫你排出最適合的平台。</p>
    </section>
    <section class="panel quiz-panel">
      <h3>1. 你喜歡哪些類型？</h3>
      <div class="quiz-genres">
        ${genres.map((g) => `<button type="button" class="quiz-genre ${picked.has(g.code) ? "on" : ""}" data-genre="${g.code}">
          <span class="quiz-genre-icon">${g.icon}</span><b>${esc(g.label)}</b><span class="small muted">${g.count} 部</span></button>`).join("")}
      </div>
      <h3 style="margin-top:20px">2. 比較常看電影還是影集？</h3>
      <div class="filters" style="margin:8px 0 0">
        ${kinds.map((k) => `<span class="chip ${kind === k.code ? "on" : ""}" data-qkind="${k.code}">${esc(k.label)}</span>`).join("")}
      </div>
      <div class="row" style="margin-top:22px">
        <button class="btn primary" id="quiz-submit">幫我推薦平台 →</button>
        <span class="small muted" id="quiz-hint">${picked.size ? `已選 ${picked.size} 類` : "至少選一個類型"}</span>
        ${state.me ? "" : `<span class="spacer"></span><span class="small muted">登入後會記住你的選擇</span>`}
      </div>
    </section>
    <div id="quiz-result"></div>`;

  const hint = () => ($("#quiz-hint").textContent = picked.size ? `已選 ${picked.size} 類` : "至少選一個類型");
  $$("[data-genre]").forEach((b) => (b.onclick = () => {
    const c = b.dataset.genre;
    picked.has(c) ? picked.delete(c) : picked.add(c);
    b.classList.toggle("on", picked.has(c));
    hint();
  }));
  $$("[data-qkind]").forEach((c) => (c.onclick = () => {
    kind = c.dataset.qkind;
    $$("[data-qkind]").forEach((x) => x.classList.toggle("on", x === c));
  }));
  $("#quiz-submit").onclick = async () => {
    if (!picked.size) return toast("請至少選一個類型");
    try {
      const r = await api("/api/quiz/recommend", { method: "POST", body: { genres: [...picked], kind } });
      renderQuizResult(r);
      $("#quiz-result").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) { toast(err.message); }
  };
  if (saved.prefs) $("#quiz-submit").click();   // 有存過的選擇：直接顯示上次的結果
}

function renderQuizResult(r) {
  const best = r.ranking.find((p) => p.code === r.best);
  const maxScore = Math.max(1, ...r.ranking.map((p) => p.score));
  const titleChips = (list) => list.map((t) => `
    <button class="quiz-title" data-title="${t.id}">${miniPoster(t)}<span><b>${esc(t.title)}</b>
      <span class="small muted">${esc(t.kind)}${t.access === "rent" ? `・租借 NT$${t.price}` : ""}・${esc(t.match.join("、"))}</span></span></button>`).join("");
  $("#quiz-result").innerHTML = `
    ${best ? `
    <section class="quiz-best" style="--pc:${best.color}">
      <div class="quiz-best-tag">最適合你的平台</div>
      <h2>${esc(best.name)} ${best.owned ? `<span class="pro-badge">你已訂閱</span>` : ""}</h2>
      <p>${esc(r.tip)}</p>
      <div class="quiz-titles">${titleChips(best.titles)}</div>
      ${best.titles[0] ? `<a class="btn primary" href="/go/${best.titles[0].id}/${best.code}" target="_blank" rel="noopener">前往 ${esc(best.name)} ↗</a>` : ""}
    </section>` : `<section class="panel"><h2>還找不到適合的平台</h2><p class="muted">${esc(r.tip)}</p></section>`}

    <section class="section" style="margin-top:28px">
      <div class="section-head"><h2>各平台比較</h2><span class="muted small">依符合作品數排名</span></div>
      <div class="quiz-rank">
        ${r.ranking.map((p, i) => `
          <div class="panel quiz-rank-row ${p.score ? "" : "dim"}" style="--pc:${p.color}">
            <div class="quiz-rank-no">${i + 1}</div>
            <div style="flex:1;min-width:0">
              <div class="row"><b>${esc(p.name)}</b>${p.owned ? `<span class="pro-badge">已訂閱</span>` : ""}
                <span class="spacer"></span><span class="small">月費 NT$ ${p.price}${p.per_title ? `・每部約 NT$ ${p.per_title}` : ""}</span></div>
              <div class="bar" style="margin:8px 0"><i style="width:${(p.score / maxScore) * 100}%;background:var(--pc)"></i></div>
              <div class="small muted">${p.count ? `符合 ${p.count} 部：${p.titles.map((t) => esc(t.title)).join("、")}` : "目前片庫中沒有符合的作品"}</div>
            </div>
          </div>`).join("")}
      </div>
    </section>

    ${r.cinema.length ? `
    <section class="section">
      <div class="section-head"><h2>院線也有你會喜歡的 🎬</h2><span class="muted small">現正上映</span></div>
      <div class="quiz-titles">${titleChips(r.cinema)}</div>
    </section>` : ""}

    <p class="small muted">推薦依據本站片庫的 ${r.catalog_size} 部作品計算：訂閱內含的作品算 1 分、要另外租借的算 0.5 分，同一部符合越多你選的類型分數越高；同分時月費便宜的排前面。
      片庫會持續擴充，各平台實際上架內容請以平台公告為準。</p>
    <div class="row"><button class="btn" id="quiz-again">重新選擇</button>
      ${state.me ? `<a class="btn ghost" href="#/me">到「我的」設定已訂閱的平台</a>` : `<button class="btn ghost" id="quiz-login">登入，記住我的選擇</button>`}</div>`;
  $("#quiz-again").onclick = () => window.scrollTo({ top: 0, behavior: "smooth" });
  const ql = $("#quiz-login");
  if (ql) ql.onclick = () => openAuth();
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
    else if (name === "reset") await viewReset(params);
    else if (name === "save") await viewSave(params);
    else if (name === "legal") viewLegal(seg[1]);
    else if (name === "quiz") await viewQuiz(params);
    else if (name === "u" && seg[1]) await viewProfile(decodeURIComponent(seg[1]));
    else if (name === "shared" && seg[1]) await viewShared(seg[1]);
    else if (name === "orders" && seg[1]) await viewOrder(decodeURIComponent(seg[1]));
    else if (name === "join") { await viewHome(); if (!state.me) openAuth("register", params.get("ref") || ""); }
    else view.innerHTML = `<div class="empty">找不到頁面</div>`;
  } catch (err) {
    if (err.status === 401) { await loadMe(); return loginWall("請重新登入"); }
    view.innerHTML = `<div class="empty">載入失敗：${esc(err.message)}</div>`;
  }
}
const routeName = () => (location.hash.slice(1) || "/").split("?")[0].split("/").filter(Boolean)[0] || "home";
let lastRoute = routeName();
window.addEventListener("hashchange", () => {
  const now = routeName(), stay = lastRoute === "search" && now === "search";
  lastRoute = now;
  closeModal();
  route();
  if (!stay) {
    window.scrollTo(0, 0);   // 在搜尋頁內改條件不要捲回頁首
    Object.assign(SEARCH_UI, { open: null, notice: "", undo: null });   // 從別頁進搜尋頁：兩區都收起
  }
});

(async function init() {
  [state.platforms, state.config] = await Promise.all([api("/api/platforms"), api("/api/config")]);
  if (state.config.tmdb) $("#tmdb-credit").hidden = false;
  if (state.config.justwatch) $("#jw-credit").hidden = false;
  setTheme(document.documentElement.dataset.theme || "light");
  $("#theme-btn").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  await loadMe();
  await route();
  maybeOfferQuiz();
})();
