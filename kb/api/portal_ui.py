"""Web 问答门户单页 UI —— FR-07-01 / FR-07-08 / FR-07-09 / FR-07-10。"""

PORTAL_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>企业知识助手</title>
<style>
body{font-family:sans-serif;margin:16px;max-width:900px}
textarea,input{width:100%;box-sizing:border-box;margin:4px 0}
.row{display:flex;gap:8px;flex-wrap:wrap}
button{padding:6px 12px}
.answer{border:1px solid #ddd;padding:8px;margin:8px 0}
.star{cursor:pointer;font-size:18px}
.cite{font-size:12px;color:#555}
@media (max-width:600px){body{margin:8px}.row{flex-direction:column}}
</style>
</head>
<body>
<h1 id="title" data-zh="企业知识助手" data-en="Enterprise Knowledge Assistant">企业知识助手</h1>
<label><input id="principal" value="alice" placeholder="principal"></label>
<label><input id="tenant" value="default" placeholder="tenant"></label>
<label><input id="channel" value="web" placeholder="channel"></label>
<label>语言 / Language:
<select id="lang">
<option value="zh">中文</option><option value="en">English</option></select></label>
<textarea id="question" rows="3" placeholder="输入问题，例如：报销标准是什么？"></textarea>
<div class="row">
  <button id="ask">提问 / Ask</button>
  <button id="export">导出历史 Markdown / Export</button>
</div>
<pre id="status"></pre>
<h2>回答</h2>
<div id="answers"></div>
<h2>历史 / History</h2>
<div id="history"></div>
<h2>收藏 / Favorites</h2>
<div id="favorites"></div>
<script>
const $ = (id) => document.getElementById(id);
const I18N = {
  zh: {ask: "提问", export: "导出历史 Markdown", history: "历史", favorites: "收藏",
       empty: "暂无记录", copy: "分享链接"},
  en: {ask: "Ask", export: "Export History", history: "History", favorites: "Favorites",
       empty: "No records", copy: "Share link"},
};
function authHeaders() {
  return {
    "content-type": "application/json",
    "x-principal-id": $("principal").value,
    "x-tenant-id": $("tenant").value,
  };
}
async function syncLibrary() {
  try {
    const hres = await fetch("/v1/history?limit=50", {headers: authHeaders()});
    if (hres.status === 200) {
      const data = await hres.json();
      history = (data.history || []).map((h) => ({
        question: h.raw_text || "(提问原文未留存)",
        text: h.answer_text || "",
        answer_id: h.answer_id || "",
        query_id: h.query_id || "",
        citations: [],
      }));
    }
    const fres = await fetch("/v1/favorites", {headers: authHeaders()});
    if (fres.status === 200) {
      const data = await fres.json();
      favorites = (data.favorites || []).map((f) => ({
        question: f.answer_id,
        text: f.answer_text || "",
        answer_id: f.answer_id,
        citations: [],
      }));
    }
    renderLists();
  } catch (e) { /* 保持本地缓存作为降级 */ }
}
let lang = localStorage.getItem("kb_lang") || "zh";
let history = JSON.parse(localStorage.getItem("kb_history") || "[]");
let favorites = JSON.parse(localStorage.getItem("kb_favorites") || "[]");
function applyLang() {
  const t = I18N[lang];
  $("ask").textContent = t.ask;
  $("export").textContent = t.export;
  $("question").placeholder = lang === "zh" ? "输入问题" : "Ask a question";
  document.querySelectorAll("h2")[0].textContent = t.history;
  document.querySelectorAll("h2")[1].textContent = t.favorites;
  renderLists();
}
function renderLists() {
  const t = I18N[lang];
  const groups = [
    [$("history"), history, "history"],
    [$("favorites"), favorites, "favorites"],
  ];
  for (const [el, items, key] of groups) {
    el.replaceChildren();
    if (!items.length) el.textContent = t.empty;
    for (const item of items) {
      const div = document.createElement("div");
      div.className = "answer";
      const title = document.createElement("div");
      title.textContent = item.question;
      const body = document.createElement("div");
      body.textContent = item.text;
      div.appendChild(title); div.appendChild(body);
      const star = document.createElement("span");
      star.className = "star";
      star.textContent = key === "favorites" ? "★" : "☆";
      star.onclick = () => toggleFavorite(item);
      div.appendChild(star);
      el.appendChild(div);
    }
  }
}
function toggleFavorite(item) {
  if (!item.answer_id) return;
  const idx = favorites.findIndex((x) => x.answer_id === item.answer_id);
  if (idx >= 0) {
    favorites.splice(idx, 1);
    fetch(`/v1/favorites/${encodeURIComponent(item.answer_id)}`, {
      method: "DELETE", headers: authHeaders(),
    }).catch(() => {});
  } else {
    favorites.push(item);
    fetch("/v1/favorites", {
      method: "POST", headers: authHeaders(),
      body: JSON.stringify({tenant_id: $("tenant").value, answer_id: item.answer_id}),
    }).catch(() => {});
  }
  localStorage.setItem("kb_favorites", JSON.stringify(favorites));
  renderLists();
}
$("ask").onclick = async () => {
  const question = $("question").value.trim();
  if (!question) return;
  const res = await fetch("/v1/ask", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-principal-id": $("principal").value,
      "x-channel": $("channel").value,
    },
    body: JSON.stringify({tenant_id: $("tenant").value, question}),
  });
  const data = await res.json();
  if (res.status !== 200) { $("status").textContent = JSON.stringify(data); return; }
  const item = {question, text: data.text || "", answer_id: data.answer_id,
                citations: data.citations || []};
  history.unshift(item);
  localStorage.setItem("kb_history", JSON.stringify(history.slice(0, 50)));
  const div = document.createElement("div");
  div.className = "answer";
  div.textContent = item.text;
  for (const c of item.citations) {
    const cite = document.createElement("div");
    cite.className = "cite";
    cite.textContent = `${c.doc_id || ""} ${c.section_path || ""} [${c.chunk_id || ""}]`;
    div.appendChild(cite);
  }
  $("answers").prepend(div);
  renderLists();
  syncLibrary();
};
$("export").onclick = () => {
  const lines = history.map((h, i) => `## ${i + 1}. ${h.question}\\n\\n${h.text}\\n`);
  const blob = new Blob([lines.join("\\n")], {type: "text/markdown"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "history.md";
  a.click();
};
$("lang").onchange = () => {
  lang = $("lang").value;
  localStorage.setItem("kb_lang", lang);
  applyLang();
};
applyLang();
syncLibrary();
</script>
</body>
</html>
"""

__all__ = ["PORTAL_HTML"]
