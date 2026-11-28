"""Local-only responsive UI regression with a disposable account and files.

Run alongside a local Web gateway on 8788 and web-dist HTTP server on 8787.
No production account, user data, or real AI calls are used.
"""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright
from reportlab.pdfgen import canvas
BASE=os.environ.get("RA_MOBILE_TEST_URL","http://127.0.0.1:8787")
OUT=Path(os.environ.get("RA_MOBILE_TEST_OUT","/tmp/restagent-mobile-check"))
OUT.mkdir(parents=True,exist_ok=True)

def check_width(page, name):
    page.wait_for_timeout(80)
    size=page.evaluate("""() => ({w:innerWidth, scroll:document.documentElement.scrollWidth, body:document.body.scrollWidth})""")
    assert abs(size["w"]-page.viewport_size["width"])<=1 and size["scroll"]<=size["w"]+1 and size["body"]<=size["w"]+1,(name,size,page.viewport_size)
    print(name,size["w"],"OK",flush=True)

def visible_width(page, selector):
    boxes=page.locator(selector).evaluate_all("""els=>els.filter(e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden').map(e=>({id:e.id||e.className,left:e.getBoundingClientRect().left,right:e.getBoundingClientRect().right,overflow:e.scrollWidth-e.clientWidth}))""")
    w=page.evaluate("innerWidth")
    for x in boxes:assert x["left"]>=-1 and x["right"]<=w+1,(selector,x,w)

def footer_flow(page):
    assert page.evaluate("""()=>{const f=document.querySelector('.site-foot');const m=document.querySelector('main')||document.querySelector('.cover');return getComputedStyle(f).position==='static'&&f.getBoundingClientRect().top>=m.getBoundingClientRect().bottom-1}""")

def resize(page,width,height=844):
    page.set_viewport_size({"width":width,"height":height});page.wait_for_timeout(120)

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.environ.get("RA_CHROMIUM","/usr/bin/chromium"),headless=True,args=["--no-sandbox","--disable-dev-shm-usage"])
    ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,device_scale_factor=1,reduced_motion="reduce")
    page=ctx.new_page()
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto(BASE+"/login.html")
    page.locator("#username").fill("testadmin");page.locator("#password").fill("Local-Test-Password-27")
    page.locator("#submit").click()
    page.wait_for_selector("#wordmark")
    # Cover: all controls are in bounds, logo/title are separated, footer is in flow.
    for width in (320,360,375,390,428,768):
        resize(page,width)
        check_width(page,"cover")
        visible_width(page,".web-cover-header .cover-logo,.web-cover-actions>*")
        footer_flow(page)
        assert page.evaluate("""()=>document.querySelector('.web-cover-header').getBoundingClientRect().bottom <= document.querySelector('.wordmark').getBoundingClientRect().top""")
    resize(page,390)
    page.screenshot(path=str(OUT/"cover-390.png"),full_page=True)
    page.locator("a[data-go=app]").click()
    page.wait_for_selector("#stageList")
    page.wait_for_function("document.querySelector('#apiState').textContent !== '检测中…'")
    for width in (320,360,375,390,428,768,1024,1440):
        resize(page,width)
        check_width(page,"workbench setup")
        visible_width(page,".topbar .brand,.topbar-right .btn,#apiState")
        if width<=900:footer_flow(page)
    resize(page,390)
    page.screenshot(path=str(OUT/"app-390.png"),full_page=True)
    # All top toolbar operations remain reachable.
    page.locator("#btnRecent").click();page.wait_for_selector("#recentPop")
    check_width(page,"recent")
    page.locator("#btnRecent").click()
    for open_id,drawer,close in (("btnRules","rulesDrawer","btnCloseRules"),("btnSettings","drawer","btnCloseDrawer"),("btnAdmin","adminDrawer","btnCloseAdmin")):
        page.locator("#"+open_id).click();page.wait_for_selector("#"+drawer)
        visible_width(page,"#"+drawer)
        page.locator("#"+close).click()
    # Real local document review and original export controls.
    page.locator("#chkMechanic").check()
    page.locator("#btnDemo").click() # Original demo automatically starts the review.
    page.wait_for_selector("#viewResults",timeout=30000)
    for width in (320,390,428,768):
        resize(page,width);check_width(page,"document results")
        footer_flow(page)
    resize(page,390)
    page.locator("#btnToggleSide").click()
    page.wait_for_selector("#sideList.is-open")
    visible_width(page,"#sideList,#webCloseSide")
    page.locator("#findingList [data-id]").first.click()
    assert not page.locator("#sideList").evaluate("el=>el.classList.contains('is-open')")
    page.wait_for_selector("#detail [data-act=accept]")
    page.screenshot(path=str(OUT/"result-390.png"),full_page=True)
    with page.expect_response(lambda r:"/decide" in r.url and r.status==200):
        page.locator("#detail [data-act=accept]").click()
    page.locator("#btnExport").click()
    page.wait_for_selector("#exportBanner a")
    check_width(page,"export banner")
    # PDF upload, original page image & zoom inside its own scroller.
    page.locator("#btnNew").click()
    page.locator("[data-stage=third]").click()
    pdf=OUT/"layout-サンプル.pdf"
    c=canvas.Canvas(str(pdf));c.drawString(32,720,"ReSTAgent mobile layout review test");c.showPage();c.save()
    page.locator("#pdfInput").set_input_files(str(pdf))
    page.locator("#thirdVision").uncheck()
    page.wait_for_function("!document.querySelector('#btnStart').disabled")
    page.locator("#btnStart").click()
    page.wait_for_selector("#thirdResults",timeout=35000)
    assert not page.locator("#docResults").is_visible(), "Previous Word results must not appear in third review"
    page.locator("#btnToggleSide").click()
    assert not page.locator("#sideList").evaluate("el=>el.classList.contains('is-open')")
    page.wait_for_function("document.querySelector('#thirdPageWrap img')?.naturalWidth>0")
    check_width(page,"third result")
    page.locator("#thirdZoomIn").click();page.locator("#thirdZoomIn").click()
    check_width(page,"third zoom")
    page.locator("#thirdFit").click()
    page.screenshot(path=str(OUT/"third-390.png"),full_page=True)
    # Independent campaign workbench.
    page.goto(BASE+"/campaign.html")
    page.wait_for_selector("#campSetup")
    for width in (320,390,428,768,1440):
        resize(page,width);check_width(page,"campaign setup")
        visible_width(page,".camp-topbar .camp-back,.camp-brand,.web-camp-actions>*")
        if width<=900:footer_flow(page)
    resize(page,390)
    page.screenshot(path=str(OUT/"campaign-390.png"),full_page=True)
    sample=Path("samples/示例稿_待审.docx").resolve()
    page.locator("#campFile").set_input_files(str(sample))
    page.locator("#btnCampStart").click()
    page.wait_for_selector("#campResult",timeout=35000)
    check_width(page,"campaign result")
    assert page.locator("#btnCampDocx").get_attribute("href").startswith("/api/campaign/")
    page.goto(BASE+"/account.html")
    page.wait_for_selector("#who")
    check_width(page,"account")
    assert not errors,errors
    browser.close()
print("Responsive UI smoke test passed.",flush=True)
