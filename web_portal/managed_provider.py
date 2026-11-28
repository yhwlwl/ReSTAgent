"""Web-only built-in OpenCode Go text provider. Never put the key in user configs."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
import uuid

import httpx

from app import config
from app.review import llm

BASE = "https://opencode.ai/inference/go/openai/v1"
USAGE = "https://opencode.ai/inference/go/v1/usage"
FLASH = "deepseek-v4.1-flash"
PRO = "deepseek-v4-pro"
MODELS = {"light": FLASH, "standard": FLASH, "strict": PRO, "max": PRO}
# A non-secret marker for the original engine's availability checks, never a credential.
MARKER = "restagent-managed-opencode-go"
OriginalClient = llm.Client
original_probe = llm.probe
original_masked = config.masked


def key_file() -> Path:
    return Path(os.environ.get("RESTAGENT_WEB_DATA", "./web-data")) / "private" / "opencode-go.key"


def read_key() -> str:
    try:
        p = key_file()
        if p.is_symlink() or p.stat().st_mode & 0o077:
            return ""
        return p.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def overlay(cfg: dict) -> dict:
    api = cfg["api"]
    # Existing personal credentials and independent visual providers remain supported.
    if api.get("api_key") and api["api_key"] != MARKER:
        return cfg
    api["api_key"] = ""
    if not read_key():
        return cfg
    api.update(base_url=BASE, api_key=MARKER)
    cfg["models"].update(MODELS)
    cfg["pricing"].update(input_per_m=0.0, output_per_m=0.0)
    return cfg


def masked(cfg: dict) -> dict:
    out = original_masked(cfg)
    if cfg.get("api", {}).get("api_key") == MARKER:
        out["api"].update(api_key_hint="服务器内置 · OpenCode Go", managed=True)
    return out


class ManagedClient(OriginalClient):
    def __init__(self, cfg, section="api"):
        super().__init__(cfg, section)
        self.managed = self.api_key == MARKER
        # One session per real review client/document, reused for its chunks and retries.
        self.session_id = uuid.uuid4().hex

    def available(self):
        if self.managed:
            return self.section == "api" and self.base_url == BASE and bool(read_key())
        return super().available()

    def _headers(self, key):
        return {"Authorization": "Bearer " + key, "User-Agent": "ReSTAgent/1.0",
                "x-opencode-session": self.session_id, "Content-Type": "application/json"}

    def _check_quota(self, client):
        try:
            r = client.get(USAGE, timeout=12)
            r.raise_for_status()
            meters = r.json()["usage"]
            if any(meters[k].get("status") != "ok" for k in ("rolling", "weekly", "monthly")):
                raise llm.LLMError("OpenCode Go 订阅额度已达限制，请在额度重置后重试；未切换为按量渠道。")
        except llm.LLMError:
            raise
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise llm.LLMError("无法确认 OpenCode Go 订阅额度，请稍后重试。") from None

    def _record(self, usage):
        if not isinstance(usage, dict):
            return
        meta = usage.get("opencode") or {}
        if meta.get("billing_source") == "balance":
            raise llm.LLMError("OpenCode 返回了按量计费，请管理员检查 Extra Usage 设置后再试。")
        self._count({"usage": usage})

    @staticmethod
    def _status(response):
        if response.status_code == 200:
            return
        code = response.status_code
        hints = {401: "凭据无效，请联系管理员。", 403: "订阅或模型权限受限，请联系管理员。",
                 429: "额度或频率受限，请稍后重试。"}
        raise llm.LLMError("OpenCode Go HTTP %d：%s" % (code, hints.get(code, "服务暂不可用。")))

    def chat(self, messages, model, temperature=0.2, max_tokens=8192, cancel=None,
             stream=False, on_delta=None):
        if not self.managed:
            return super().chat(messages, model, temperature, max_tokens, cancel, stream, on_delta)
        if not self.available():
            raise llm.LLMError("当前内置 DeepSeek 是文本模型；三审视觉需要另配支持图片的模型。")
        # The shared credential can only call the fixed, first-party Go text endpoints.
        if model not in MODELS.values() or any(not isinstance(m.get("content"), str) for m in messages):
            raise llm.LLMError("此模型或输入格式不支持内置 OpenCode Go 渠道。")
        key = read_key()
        if not key:
            raise llm.LLMError("服务器内置 API Key 未配置，请联系管理员。")
        if cancel is not None and cancel.is_set():
            raise llm.LLMError("已取消")
        use_stream = bool(stream and on_delta is not None)
        payload = {"model": model, "messages": messages, "temperature": temperature, "stream": use_stream}
        if max_tokens and int(max_tokens) > 0:
            payload["max_tokens"] = int(max_tokens)
        if use_stream:
            payload["stream_options"] = {"include_usage": True}
        try:
            with httpx.Client(headers=self._headers(key), timeout=self.timeout_override or self.timeout,
                              trust_env=False, follow_redirects=False) as client:
                self._check_quota(client)
                if use_stream:
                    parts = []
                    usage = None
                    finish = ""
                    with client.stream("POST", BASE + llm.CHAT_PATH, json=payload) as response:
                        self._status(response)
                        for line in response.iter_lines():
                            if cancel is not None and cancel.is_set():
                                raise llm.LLMError("已取消")
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                break
                            obj = json.loads(data)
                            if obj.get("usage"):
                                usage = obj["usage"]
                            choices = obj.get("choices") or []
                            if not choices:
                                continue
                            choice = choices[0]
                            finish = choice.get("finish_reason") or finish
                            # Reasoning is not the final JSON; never mix it into findings.
                            content = (choice.get("delta") or {}).get("content")
                            if content:
                                parts.append(content)
                                try:
                                    on_delta(content)
                                except Exception:
                                    pass
                    text = "".join(parts).strip()
                    if usage:
                        self._record(usage)
                    else:
                        self.usage["prompt_tokens"] += int(sum(len(m["content"]) for m in messages) / 1.6)
                        self.usage["completion_tokens"] += int(len(text) / 1.6)
                        self.usage["calls"] += 1
                        self.usage["estimated"] += 1
                else:
                    response = client.post(BASE + llm.CHAT_PATH, json=payload)
                    self._status(response)
                    obj = response.json()
                    self._record(obj.get("usage"))
                    choice = (obj.get("choices") or [{}])[0]
                    finish = choice.get("finish_reason") or ""
                    text = ((choice.get("message") or {}).get("content") or "").strip()
                if finish == "length":
                    raise llm.LLMError("模型输出被上限截断，请调大输出上限或减小单块字数。")
                if not text:
                    raise llm.LLMError("OpenCode Go 未返回最终审查内容。")
                return text
        except llm.LLMError:
            raise
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            # Do not expose provider error bodies or accidentally retry a billed stream.
            raise llm.LLMError("OpenCode Go 请求未完成，请稍后重试。") from None


def probe(cfg, model):
    if cfg.get("api", {}).get("api_key") != MARKER:
        return original_probe(cfg, model)
    client = ManagedClient(cfg)
    t0 = time.monotonic()
    result = {"ok": False, "base": BASE, "chat_url": BASE + llm.CHAT_PATH, "model": model,
              "attempts": [], "hint": ""}
    try:
        reply = client.chat([{"role": "user", "content": "请校对错别字，只回复正确句子：科协活懂即将开始。"}],
                            model, max_tokens=512)
        result.update(ok=True, reply=reply[:40])
        result["attempts"].append({"name": "OpenCode Go 文本校对", "status": 200, "url": result["chat_url"]})
    except llm.LLMError as e:
        result.update(error=str(e), hint=str(e))
    result["ms"] = int((time.monotonic() - t0) * 1000)
    return result


def install():
    """Install before importing the original server and its review pipeline."""
    config._runtime_overlay = overlay
    config.masked = masked
    llm.Client = ManagedClient
    llm.probe = probe
