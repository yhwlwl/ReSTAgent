"""Build Pages static assets without editing the original desktop frontend."""
import argparse
import shutil
import json
import re
from urllib.parse import urlsplit
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
SRC=ROOT/"web"
PORTAL=ROOT/"web_portal"

def main():
    p=argparse.ArgumentParser();p.add_argument("--api",required=True);p.add_argument("--out",default="web-dist")
    a=p.parse_args(); out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    static=out/"static";static.mkdir(exist_ok=True)
    for f in SRC.iterdir():
        if f.is_file() and f.suffix not in (".html",):shutil.copy2(f,static/f.name)
    for name in ("portal.js","portal.css","account.js","login.js","responsive.css","responsive.js"):
        shutil.copy2(PORTAL/name,static/name)
    (static/"api-base.js").write_text("window.RESTAGENT_API_BASE = "+json.dumps(a.api.rstrip("/"))+";\n")
    inject='<link rel="stylesheet" href="/static/responsive.css" /><script src="/static/api-base.js"></script><script src="/static/portal.js"></script><script defer src="/static/responsive.js"></script>'
    for source,dest in (("cover.html","index.html"),("index.html","app.html"),("campaign.html","campaign.html")):
        s=(SRC/source).read_text().replace("</head>",inject+"\n</head>").replace("width=device-width, initial-scale=1","width=device-width, initial-scale=1, viewport-fit=cover")
        # Explicit HTML paths work on local hosting and Pages' clean URL routing.
        s=s.replace('href="/app','href="/app.html').replace('href="/campaign','href="/campaign.html')
        if source=="cover.html":
            s=s.replace("在自己的电脑上，","在浏览器中，").replace("仅本机运行","科协内部 · Web")
            # Move existing controls and logo into a proper flow header; no floating overlap.
            m=re.search(r'(<button id="btnCoverTheme".*?</button>)\s*(<a class="cover-tools".*?</a>)\s*(<img class="cover-logo"[^>]+/>)',s,re.S)
            assert m, "Original cover markup changed"
            account='<a href="/account.html" class="web-cover-account" aria-label="账号管理">账号<span class="web-account-sep"> · </span><span data-web-user>管理</span></a>'
            s=s[:m.start()]+'<header class="web-cover-header">'+m[3]+'<nav class="web-cover-actions" aria-label="工作台设置">'+m[2]+m[1]+account+'</nav></header>'+s[m.end():]
        elif source=="index.html":
            s=s.replace("本机运行 · 数据不外传","网页工作台 · 账号文件隔离")
            s=s.replace('<body>', '<body class="web-app-body">', 1)
            s=s.replace('<div class="topbar-right">\n    <span id="apiState" class="pill pill-muted">检测中…</span>', '<span id="apiState" class="pill pill-muted">检测中…</span>\n  <div class="topbar-right">')
            s=s.replace('<button id="btnSettings"', '<a href="/account.html" class="btn btn-ghost">账号</a><button id="btnSettings"')
            s=s.replace('<aside class="side" id="sideList">','<aside class="side" id="sideList"><div class="web-side-close"><span>意见清单</span><button id="webCloseSide" class="btn btn-ghost" type="button">关闭</button></div>')
            s=s.replace("只用本地规则（不调用模型，离线可用、零成本）","只用规则（不调用模型，零 AI 成本）").replace("Key 只保存在本机 config.json，不会发往除你所填 API 之外的地方。","Key 保存在服务器的个人配置中，仅用于已授权的模型服务。")
        else:
            s=s.replace('<button id="btnTheme"', '<div class="web-camp-actions"><a href="/account.html" class="btn btn-ghost btn-mini">账号</a><button id="btnTheme"')
            s=s.replace('深色</button>\n</header>', '深色</button></div>\n</header>')
        (out/dest).write_text(s)
    for name in ("login.html","account.html"):
        s=(PORTAL/name).read_text().replace("width=device-width,initial-scale=1","width=device-width,initial-scale=1,viewport-fit=cover")
        (out/name).write_text(s)
    f=static/"app.js";s=f.read_text()
    s=s.replace('if (!window.EventSource) return;', '')
    s=s.replace('new EventSource(`/api/jobs/${jobId}/stream`)','RA.eventSource(`/api/jobs/${jobId}/stream`)')
    s=s.replace('没有访问权限：请用桌面启动器打开，或带上 ?t=令牌','登录已失效，请重新登录')
    s=s.replace('<div class="path">${esc(it.path)}</div>','')
    s=s.replace('<button class="btn btn-mini" data-open="${esc(it.path)}">用 Word 打开</button>','')
    # Word history and third results share the same page, but are different views.
    s=s.replace('function renderResults() {\n  const r = curResult();\n  if (!r) return;', 'function renderResults() {\n  const r = curResult();\n  if (!r) return;\n  $("#docResults").classList.remove("is-hidden");\n  $("#thirdResults").classList.add("is-hidden");\n  ["btnExport", "btnExportAll"].forEach(id => document.getElementById(id)?.classList.remove("is-hidden"));')
    s=s.replace('$("#btnToggleSide")?.addEventListener("click", () => {\n    $("#sideList")?.classList.toggle("is-open");', '$("#btnToggleSide")?.addEventListener("click", () => {\n    if (!$("#thirdResults").classList.contains("is-hidden")) { $("#thirdList").scrollIntoView({block:"start",behavior:"smooth"}); return; }\n    $("#sideList")?.classList.toggle("is-open");')
    f.write_text(s)
    f=static/"third.js";s=f.read_text()
    s=s.replace('document.querySelector(".workbench")', 'document.getElementById("docResults")')
    s=s.replace('if (wb) wb.classList.add("is-hidden");','if (wb) wb.classList.add("is-hidden");\n    el("sideList")?.classList.remove("is-open");')
    needle='wrap.innerHTML = \'<div class="page-inner" style="width:\' + dispW + \'px"><img src="/api/third/\''
    assert needle in s
    s=s.replace(needle,'wrap.innerHTML = \'<div class="page-inner" style="width:\' + dispW + \'px"><img data-src="/api/third/\'')
    s=s.replace('const label = el("thirdZoomLabel");','const pageImg = wrap.querySelector("img[data-src]");\n    RA.image(pageImg, pageImg.dataset.src).catch(e => toast(e.message, true));\n    const label = el("thirdZoomLabel");')
    f.write_text(s)
    api_origin = urlsplit(a.api).scheme + "://" + urlsplit(a.api).netloc
    (out/"_headers").write_text("/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: no-referrer\n  X-Robots-Tag: noindex, nofollow\n  X-Frame-Options: DENY\n  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self' "+api_origin+"; object-src 'none'; frame-ancestors 'none'\n")
    print("Web frontend:",out)
if __name__=="__main__":main()
