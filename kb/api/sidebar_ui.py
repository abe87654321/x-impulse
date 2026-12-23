"""坐席侧边栏嵌入组件 —— FR-07-06。"""

SIDEBAR_HTML = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>知识助手侧边栏</title>
<style>body{font-family:sans-serif;margin:8px;width:320px;max-width:100%}
textarea{width:100%;box-sizing:border-box}.answer{border:1px solid #ddd;padding:6px;margin:6px 0}
.cite{font-size:12px;color:#555}</style></head>
<body>
<div id="sidebar">
<h3>知识助手 Sidebar</h3>
<textarea id="question" rows="2" placeholder="输入客户问题"></textarea>
<button id="ask">查询</button>
<pre id="status"></pre>
<div id="answers"></div>
</div>
<script>
const $ = (id) => document.getElementById(id);
$("ask").onclick = async () => {
  const question = $("question").value.trim();
  if (!question) return;
  const params = new URLSearchParams(location.search);
  const res = await fetch("/v1/ask", {
    method: "POST",
    headers: {"content-type": "application/json",
      "x-principal-id": params.get("principal") || "agent",
      "x-channel": "sidebar"},
    body: JSON.stringify({tenant_id: params.get("tenant") || "default", question}),
  });
  const data = await res.json();
  if (res.status !== 200) { $("status").textContent = JSON.stringify(data); return; }
  const div = document.createElement("div");
  div.className = "answer";
  div.textContent = data.text || "";
  for (const c of data.citations || []) {
    const cite = document.createElement("div");
    cite.className = "cite";
    cite.textContent = `${c.doc_id || ""} ${c.section_path || ""} [${c.chunk_id || ""}]`;
    div.appendChild(cite);
  }
  $("answers").prepend(div);
};
</script>
</body></html>
"""

__all__ = ["SIDEBAR_HTML"]
