"""Run against a disposable gateway with admin/member smoke accounts, never production."""
import httpx
import time
import os
import pathlib
import tempfile
import zipfile

BASE=os.environ.get("SMOKE_URL","http://127.0.0.1:8788")
a=httpx.Client(base_url=BASE,timeout=30,trust_env=False)
b=httpx.Client(base_url=BASE,timeout=30,trust_env=False)
assert a.get("/api/config").status_code==401
for c,u,p in [(a,"testadmin","Local-Test-Password-27"),(b,"member","Local-Test-Password-28")]:
    r=c.post("/api/web/login",json={"username":u,"password":p})
    print("login",u,r.status_code,flush=True);r.raise_for_status();c.headers["Authorization"]="Bearer "+r.json()["token"]
    r=c.get("/api/config");print("config",r.status_code,flush=True);r.raise_for_status()
    r=c.get("/api/health");print("health",r.status_code,flush=True);r.raise_for_status()
assert b.get("/api/web/users").status_code==403
r=a.post("/api/demo",json={});print("demo",r.status_code,flush=True);r.raise_for_status();fid=r.json()["file_id"]
assert b.post("/api/jobs",json={"file_ids":[fid],"stage":"second","level":"standard","mechanic":True}).status_code==400
r=a.post("/api/jobs",json={"file_ids":[fid],"stage":"second","level":"standard","mechanic":True})
print("job create",r.status_code,flush=True);r.raise_for_status();j=r.json()["id"]
assert b.get("/api/jobs/"+j).status_code==404
for _ in range(40):
    r=a.get("/api/jobs/"+j);r.raise_for_status();job=r.json()
    if job["status"] not in ("queued","running"):break
    time.sleep(.5)
print("job",job["status"],flush=True)
assert job["status"]=="done"
findings=job["files"][0]["result"]["findings"];assert findings
f=findings[0];print("findings",len(findings),flush=True)
r=a.post("/api/jobs/"+j+"/decide",json={"file_id":fid,"finding_id":f["id"],"status":"accepted"})
print("decide",r.status_code,flush=True);r.raise_for_status()
r=a.post("/api/jobs/"+j+"/export",json={"file_id":fid});print("export",r.status_code,flush=True);r.raise_for_status()
p=r.json()["path"]
assert b.get("/api/download",params={"path":p}).status_code==404
r=a.get("/api/download",params={"path":p});print("download",r.status_code,len(r.content),flush=True);r.raise_for_status();assert r.content[:2]==b"PK"
assert a.post("/api/admin/login",json={"password":"Local-Test-Password-27"}).status_code==200
assert b.post("/api/admin/login",json={"password":"Local-Test-Password-28"}).status_code==403
assert a.post("/api/config",json={"api":{"base_url":"http://example.com/v1"}}).status_code==400
assert a.get("/api/history").status_code==200
assert a.post("/api/open",json={}).status_code==404
print("Basic workbench, export and account separation checks passed",flush=True)
# Verify multipart + native PDF rendering + campaign Word/Markdown export.
from io import BytesIO
from reportlab.pdfgen import canvas
buf=BytesIO();pdf=canvas.Canvas(buf);pdf.drawString(48,720,"Testing original ReSTAgent PDF layout review.");pdf.showPage();pdf.save()
r=a.post("/api/third",params={"vision":"0"},files={"pdf":("preview.pdf",buf.getvalue(),"application/pdf")})
print("third create",r.status_code,flush=True);r.raise_for_status();tid=r.json()["id"]
for _ in range(60):
    r=a.get("/api/third/"+tid);r.raise_for_status();v=r.json()
    if v["status"] not in ("running","pending","queued"):break
    time.sleep(.3)
assert v["status"]=="done",v
r=a.get("/api/third/"+tid+"/page/1");r.raise_for_status();assert r.content.startswith(b"\x89PNG")
r=a.get("/api/third/"+tid+"/report");r.raise_for_status();assert "三审报告" in r.text
print("PDF render and Markdown report passed",flush=True)
sample=pathlib.Path("samples/示例稿_待审.docx")
r=a.post("/api/campaign",files={"file":(sample.name,sample.read_bytes(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")},data={"submission":"协内自用"})
print("campaign create",r.status_code,flush=True);r.raise_for_status();cid=r.json()["id"]
for _ in range(60):
    r=a.get("/api/campaign/"+cid);r.raise_for_status();v=r.json()
    if v["status"] not in ("running","pending","queued"):break
    time.sleep(.3)
assert v["status"]=="done",v
print("campaign result",v["result"]["verdict"],flush=True)
r=a.get("/api/campaign/"+cid+"/docx");r.raise_for_status();assert r.content.startswith(b"PK")
r=a.get("/api/campaign/"+cid+"/report");r.raise_for_status()
print("Campaign export passed (no paid model used)",flush=True)
