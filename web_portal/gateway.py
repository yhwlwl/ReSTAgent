"""Authenticated Web boundary and per-account worker supervisor.

The original review, campaign, layout and document engines remain in the child
process, using their original HTTP API with a unique internal token and directory.
"""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import shutil
import tempfile
import time
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.datastructures import UploadFile
from . import accounts

BASE = Path(__file__).resolve().parent.parent
DATA = accounts.ROOT
ORIGINS = [x.strip().rstrip("/") for x in os.environ.get("RESTAGENT_WEB_ORIGINS",
    "http://127.0.0.1:8787,http://localhost:8787").split(",") if x.strip()]
PROVIDERS = set(x.strip().lower() for x in os.environ.get("RESTAGENT_PROVIDER_HOSTS",
    "api.deepseek.com,api.openai.com,opencode.ai,openrouter.ai,api.siliconflow.cn,dashscope.aliyuncs.com").split(",") if x.strip())
MAX_WORKERS = int(os.environ.get("RESTAGENT_MAX_WORKERS", "3"))
IDLE_SECONDS = int(os.environ.get("RESTAGENT_WORKER_IDLE", "1800"))
MAX_UPLOAD = 320 * 1024 * 1024
MAX_JSON = 1024 * 1024
WORKERS = {}
LOCK = asyncio.Lock()
FAILS = {}
DUMMY_HASH = accounts.password_hash(secrets.token_urlsafe(24))

@asynccontextmanager
async def lifespan(app):
    accounts.connect().close()
    cleaner = asyncio.create_task(cleanup())
    yield
    cleaner.cancel()
    for w in list(WORKERS.values()):
        stop_worker(w)

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET","POST","DELETE","OPTIONS"],
                   allow_headers=["Authorization","Content-Type","X-Admin-Token","Last-Event-ID"],
                   expose_headers=["Content-Disposition"], max_age=600)

@app.middleware("http")
async def secure_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response

@app.exception_handler(HTTPException)
async def errors(request, exc):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)

def token(request):
    value = request.headers.get("authorization","")
    return value[7:] if value.startswith("Bearer ") else ""

def user_for(request, admin=False):
    user = accounts.authenticate(token(request))
    if not user:
        raise HTTPException(401, "请先登录")
    if admin and user["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user

async def read_json(request, size=MAX_JSON):
    try:
        parts = bytearray()
        async for chunk in request.stream():
            if len(parts)+len(chunk)>size:
                raise HTTPException(413,"请求过大")
            parts.extend(chunk)
        body = json.loads(parts or b"{}")
        if not isinstance(body, dict):
            raise ValueError
        return body
    except HTTPException:
        raise
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "无效 JSON") from None

@app.get("/healthz")
async def health():
    return {"ok":True,"engine":"ReSTAgent v1.0","mode":"web"}

@app.post("/api/web/login")
async def login(request: Request):
    b = await read_json(request, 8192)
    username = str(b.get("username","")).strip()[:40]
    pwd = b.get("password","")
    now = time.time()
    ip = request.client.host if request.client else "unknown"
    # Both a per-user and a per-client bucket; generic response regardless of username existence.
    keys = ("u:"+username.casefold(),"ip:"+ip)
    for k in list(FAILS):
        FAILS[k] = [t for t in FAILS[k] if now-t<300]
        if not FAILS[k]: del FAILS[k]
    if any(len(FAILS.get(k,[])) >= (8 if k.startswith("u:") else 30) for k in keys):
        raise HTTPException(429,"尝试次数过多，请五分钟后重试")
    u = accounts.lookup(username)
    valid = await asyncio.to_thread(accounts.verify, pwd, u["password_hash"] if u else DUMMY_HASH)
    if not valid or not u or not u["active"]:
        for k in keys: FAILS.setdefault(k,[]).append(now)
        raise HTTPException(401,"用户名或密码错误")
    FAILS.pop(keys[0],None)
    return {"user":accounts.public(u),"token":accounts.session(u,bool(b.get("remember")))}

@app.get("/api/web/me")
async def me(request: Request):
    return {"user":accounts.public(user_for(request))}

@app.post("/api/web/logout")
async def logout(request: Request):
    accounts.revoke(token(request))
    return {"ok":True}

@app.post("/api/web/password")
async def password(request: Request):
    u=user_for(request)
    b=await read_json(request,8192)
    if not await asyncio.to_thread(accounts.verify,b.get("old",""),u["password_hash"]):
        raise HTTPException(400,"原密码不正确")
    try: await asyncio.to_thread(accounts.change_password,u["id"],b.get("new",""))
    except ValueError as e: raise HTTPException(400,str(e)) from None
    return {"ok":True}

@app.get("/api/web/users")
async def users(request: Request):
    user_for(request,True)
    return {"users":accounts.list_users()}

@app.post("/api/web/users")
async def create_user(request: Request):
    user_for(request,True)
    b=await read_json(request,8192)
    try: await asyncio.to_thread(accounts.create,b.get("username",""),b.get("password",""),b.get("role","member"))
    except ValueError as e: raise HTTPException(400,str(e)) from None
    return {"users":accounts.list_users()}

@app.post("/api/web/users/{uid}/active")
async def active_user(uid: str, request: Request):
    u=user_for(request,True)
    b=await read_json(request,8192)
    other=accounts.by_id(uid)
    if not other: raise HTTPException(404,"用户不存在")
    if uid==u["id"]: raise HTTPException(400,"不能禁用自己")
    if not isinstance(b.get("active"),bool): raise HTTPException(400,"无效状态")
    accounts.set_active(uid,b["active"])
    return {"users":accounts.list_users()}

def stop_worker(w):
    p=w["process"]
    if p.poll() is None:
        p.terminate()
        try:p.wait(timeout=2)
        except subprocess.TimeoutExpired:p.kill();p.wait(timeout=2)
    try:w["ready"].unlink(missing_ok=True)
    except OSError:pass

async def idle(w):
    if w["process"].poll() is not None: return True
    if w["requests"] > 0: return False
    try:
        async with httpx.AsyncClient(timeout=2,trust_env=False) as c:
            r=await c.get(w["url"]+"/_web/status",headers={"X-Auth-Token":w["token"]})
            return r.is_success and not r.json()["busy"]
    except Exception:
        return False

async def cleanup():
    while True:
        await asyncio.sleep(30)
        async with LOCK:
            for uid,w in list(WORKERS.items()):
                if (w["process"].poll() is not None or time.monotonic()-w["last"]>IDLE_SECONDS) and await idle(w):
                    stop_worker(w);WORKERS.pop(uid,None)

async def get_worker(user):
    uid=user["id"]
    async with LOCK:
        w=WORKERS.get(uid)
        if w and w["process"].poll() is None:
            w["last"]=time.monotonic()
            return w
        if w: stop_worker(w);WORKERS.pop(uid,None)
        # Keep active submissions intact. Reuse an idle slot only after its inactivity window.
        for key,old in list(WORKERS.items()):
            if old["process"].poll() is not None or (time.monotonic()-old["last"]>IDLE_SECONDS and await idle(old)):
                stop_worker(old);WORKERS.pop(key,None)
        if len(WORKERS)>=MAX_WORKERS:
            raise HTTPException(503,"目前审查工作台已满，请稍后再试")
        directory=DATA/"members"/uid
        directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        ready=directory/".worker-port"
        ready.unlink(missing_ok=True)
        # Set legacy admin panel's initial password to the admin account password hash
        # (no plaintext or default password). Ordinary users cannot call that panel.
        secret_path=directory/"admin_secret.json"
        if user["role"]=="admin" and not secret_path.exists():
            salt,hashed=user["password_hash"].split(":")
            secret_path.write_text(json.dumps({"salt":salt,"hash":"scrypt$16384$8$1$"+hashed,"algo":"scrypt"}))
            secret_path.chmod(0o600)
        key=secrets.token_urlsafe(32)
        env=os.environ.copy()
        env.pop("RESTAGENT_INSECURE",None)
        env.update(RESTAGENT_DATA=str(directory),RESTAGENT_SECRET_DIR=str(directory),
                   RESTAGENT_TOKEN=key,RESTAGENT_READY_FILE=str(ready))
        p=subprocess.Popen([sys.executable,"-m","web_portal.worker"],cwd=BASE,env=env,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(100):
            if p.poll() is not None:break
            if ready.exists():
                try: port=int(ready.read_text())
                except ValueError: pass
                else:
                    w={"process":p,"url":f"http://127.0.0.1:{port}","token":key,"ready":ready,
                       "directory":directory,"requests":0,"last":time.monotonic()}
                    WORKERS[uid]=w
                    return w
            await asyncio.sleep(.1)
        stop_worker({"process":p,"ready":ready})
        raise HTTPException(503,"审查引擎启动失败，请稍后再试")

def copy_upload(src, dest):
    with open(dest,"wb") as f:
        shutil.copyfileobj(src,f,length=1024*1024)

def check_model_urls(obj):
    # Restrict server-side AI configuration to explicitly trusted HTTPS AI providers.
    if isinstance(obj,dict):
        for k,v in obj.items():
            if k=="base_url" and v:
                try: u=urlsplit(v)
                except (ValueError,TypeError): raise HTTPException(400,"无效模型服务地址") from None
                if u.scheme!="https" or u.hostname not in PROVIDERS or u.username or u.password or u.port not in (None,443):
                    raise HTTPException(400,"此模型服务地址未被服务器授权；请联系管理员添加受信任渠道")
            elif isinstance(v,(dict,list)):check_model_urls(v)
    elif isinstance(obj,list):
        for x in obj:check_model_urls(x)

# Mirror the v1.0 public API surface; do not forward file-system/open or internal endpoints.
ROUTES = [
    r"config",r"health",r"history(?:/[^/]+)?",r"rules(?:/toggle|/custom)?",
    r"layout/rules(?:/reset)?",r"upload",r"demo",r"check",r"estimate",r"download",
    r"jobs(?:/[^/]+(?:/(?:stream|decide|cancel|export|export_all))?)?",
    r"third(?:/[^/]+(?:/(?:page/[0-9]+|report|download))?)?",
    r"campaign(?:/[^/]+(?:/(?:decide|docx|report))?)?",
    r"admin/(?:login|logout|state|save|password)",
]
ROUTE_RE = re.compile("(?:"+"|".join(ROUTES)+r")\Z")

@app.api_route("/api/{rest:path}",methods=["GET","POST","DELETE"])
async def proxy(rest: str,request: Request):
    if not ROUTE_RE.fullmatch(rest) or "t" in request.query_params:
        raise HTTPException(404,"未知路径")
    u=user_for(request,rest.startswith("admin/"))
    if rest=="download":
        target=request.query_params.get("path","")
        root=(DATA/"members"/u["id"]/"data"/"exports").resolve()
        try: f=Path(target).resolve(); f.relative_to(root)
        except (ValueError,OSError): raise HTTPException(404,"文件不存在") from None
        if not f.is_file(): raise HTTPException(404,"文件不存在")
    method=request.method
    content_type=request.headers.get("content-type","")
    try: length=int(request.headers.get("content-length","0"))
    except ValueError: raise HTTPException(400,"无效内容长度") from None
    limit=MAX_UPLOAD if rest in ("upload","campaign","third") else MAX_JSON
    if not 0<=length<=limit:raise HTTPException(413,"上传文件过大")
    payload=None
    if method=="POST":
        if content_type.startswith("application/json"):
            body=await read_json(request)
            if rest in ("config","admin/save"):
                check_model_urls(body)
                # Bound expensive settings introduced by the shared server environment.
                concurrency=(body.get("review") or {}).get("concurrency",2) if isinstance(body.get("review"),dict) else 2
                if not isinstance(concurrency,int) or not 1<=concurrency<=4:
                    raise HTTPException(400,"并发请求数须为 1–4")
            payload=json.dumps(body,ensure_ascii=False).encode()
            length=len(payload)
        elif content_type.startswith("multipart/form-data") and rest in ("upload","campaign","third"):
            if not length:raise HTTPException(411,"需要文件大小")
            async def stream():
                count=0
                async for chunk in request.stream():
                    count+=len(chunk)
                    if count>length or count>limit:raise ValueError("upload size")
                    yield chunk
            payload=stream()
        elif length:
            raise HTTPException(415,"不支持的上传格式")
    if rest=="third" and method=="POST" and content_type.startswith("multipart/form-data"):
        # Spool uploads to disk rather than loading a potentially 300 MiB PDF into RAM.
        w=await get_worker(u)
        incoming=w["directory"]/"incoming";incoming.mkdir(exist_ok=True,mode=0o700)
        with tempfile.TemporaryDirectory(dir=incoming) as tmp:
            try:
                async with request.form(max_files=2,max_fields=4) as form:
                    meta={}
                    for name, f in form.multi_items():
                        if not isinstance(f,UploadFile):continue
                        suffix=Path(f.filename or "").suffix.lower().lstrip(".")
                        if suffix not in ("idml","pdf") or suffix in meta:
                            raise HTTPException(400,"请选择一个 IDML 与一个 PDF 文件")
                        cap=(80 if suffix=="idml" else 300)*1024*1024
                        if (f.size or 0)>cap:raise HTTPException(413,"文件过大")
                        dest=Path(tmp)/suffix
                        await asyncio.to_thread(lambda: copy_upload(f.file,dest))
                        meta[suffix]={"path":str(dest),"name":f.filename}
                    if not meta:raise HTTPException(400,"请选择 IDML 或 PDF")
                try: scale=max(1.0,min(4.0,float(request.query_params.get("scale",2.2))))
                except ValueError:scale=2.2
                try: per_sheet=max(1,min(4,int(request.query_params.get("per_sheet",2))))
                except ValueError:per_sheet=2
                meta.update(vision=request.query_params.get("vision","1") not in ("0","false","no"),
                            per_sheet=per_sheet,scale=scale)
                async with httpx.AsyncClient(timeout=30,trust_env=False) as c:
                    r=await c.post(w["url"]+"/_web/third",json=meta,headers={"X-Auth-Token":w["token"]})
                    return JSONResponse(r.json(),status_code=r.status_code)
            except HTTPException:raise
            except Exception:raise HTTPException(400,"无法读取上传文件") from None
    w=await get_worker(u)
    w["requests"]+=1
    headers={"X-Auth-Token":w["token"],"Connection":"close"}
    if content_type: headers["Content-Type"]=content_type
    if payload is not None:headers["Content-Length"]=str(length)
    for k in ("X-Admin-Token","Last-Event-ID"):
        if request.headers.get(k):headers[k]=request.headers[k]
    client=httpx.AsyncClient(timeout=httpx.Timeout(920,connect=5),trust_env=False)
    try:
        req=client.build_request(method,w["url"]+"/api/"+rest,params=request.query_params,
                                 headers=headers,content=payload)
        res=await client.send(req,stream=True)
    except Exception:
        w["requests"]-=1
        await client.aclose()
        raise HTTPException(502,"审查引擎连接失败") from None
    response_headers={k:v for k,v in res.headers.items()
                      if k.lower() in ("content-type","content-length","content-disposition")}
    response_headers["X-Accel-Buffering"]="no"
    async def response_body():
        try:
            async for chunk in res.aiter_raw():yield chunk
        finally:
            await res.aclose();await client.aclose()
            w["requests"]-=1;w["last"]=time.monotonic()
    return StreamingResponse(response_body(), status_code=res.status_code,headers=response_headers)
