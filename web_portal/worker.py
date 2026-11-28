"""Run the untouched v1.0 HTTP engine in a private per-account process."""
import os
import shutil
import threading
import uuid
from pathlib import Path
from http.server import ThreadingHTTPServer
from . import managed_provider
managed_provider.install()
from app import server

class WorkerHandler(server.Handler):
    def do_POST(self):
        if self.path != "/_web/third":
            return super().do_POST()
        if not self._token_ok():
            return self._error("未授权", 401)
        self._body_read = 0
        try:
            body = self._json_body()
            tm = server.third_mod
            incoming = (Path(os.environ["RESTAGENT_DATA"]) / "incoming").resolve()
            folder = tm.THIRD_DIR / ("up" + uuid.uuid4().hex[:10])
            folder.mkdir(parents=True, exist_ok=True)
            inputs = {}
            for typ in ("idml", "pdf"):
                item = body.get(typ)
                if not item:
                    continue
                src = Path(item["path"]).resolve()
                src.relative_to(incoming)
                name = tm.safe_name(item["name"])
                if not name.lower().endswith("." + typ) or not src.is_file():
                    raise ValueError("文件格式不正确")
                if src.stat().st_size > tm.MAX_FILES[typ]:
                    raise ValueError("文件过大")
                dest = folder / name
                shutil.move(src, dest)
                inputs[typ] = str(dest)
            if not inputs:
                raise ValueError("请至少选择 IDML 或 PDF 文件")
            job = tm.ThirdJob(inputs.get("idml",""), inputs.get("pdf",""),
                server.config_mod.load(), vision=body.get("vision",True),
                per_sheet=body.get("per_sheet",2), scale=body.get("scale",2.2))
            with tm.THIRD.lock:
                tm.THIRD.jobs[job.id] = job
            threading.Thread(target=tm.THIRD._run,args=(job,),daemon=True).start()
            return self._json(job.to_dict())
        except (KeyError, ValueError, OSError) as e:
            return self._error("文件无法读取或格式不正确", 400)
        finally:
            self._finish()

    def do_GET(self):
        if self.path == "/_web/status":
            if not self._token_ok():
                return self._error("未授权", 401)
            # Don't evict a process while its original background work is running.
            groups = [server.MANAGER.jobs, server.third_mod.THIRD.jobs,
                      server.camp_mod.CAMP.jobs]
            busy = any(getattr(j, "status", None) in ("queued", "pending", "running")
                       for group in groups for j in list(group.values()))
            return self._json({"busy": busy})
        return super().do_GET()

def main():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), WorkerHandler)
    httpd.daemon_threads = True
    ready = Path(os.environ["RESTAGENT_READY_FILE"])
    tmp = ready.with_suffix(".tmp")
    tmp.write_text(str(httpd.server_port))
    tmp.replace(ready)
    httpd.serve_forever()

if __name__ == "__main__":
    main()
