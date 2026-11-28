"""Offline tests for the built-in provider; never contact a real AI endpoint."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from app import config
from web_portal import managed_provider as mp


class BuiltInProviderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.key = "fake-test-key-not-real"
        self.env = patch.dict(os.environ, {"RESTAGENT_WEB_DATA": self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        mp.key_file().parent.mkdir()
        mp.key_file().write_text(self.key)
        mp.key_file().chmod(0o600)

    def effective(self):
        return mp.overlay(config._deep_merge(config.DEFAULTS, {}))

    def test_overlay_and_save(self):
        path = Path(self.tmp.name) / "config.json"
        with patch.object(config, "CONFIG_PATH", path), patch.object(config, "_runtime_overlay", mp.overlay):
            cfg = config.save({"ui": {"open_word_after_export": False}})
            self.assertEqual(cfg["api"]["api_key"], mp.MARKER)
            self.assertEqual(cfg["models"]["standard"], mp.FLASH)
            self.assertEqual(cfg["models"]["strict"], mp.PRO)
            self.assertNotIn(mp.MARKER, path.read_text())
            self.assertNotIn(self.key, json.dumps(mp.masked(cfg)))
            self.assertEqual(mp.masked(cfg)["api"]["api_key"], "")
            self.assertTrue(mp.masked(cfg)["api"]["managed"])
            saved = config.save({"api": {"api_key": "my-personal-key", "base_url": "https://example.test/v1"}})
            self.assertEqual(saved["api"]["api_key"], "my-personal-key")
            self.assertEqual(saved["api"]["base_url"], "https://example.test/v1")

    def test_requests_and_reasoning(self):
        events = []
        original = httpx.Client

        def handler(req):
            events.append(req)
            self.assertEqual(req.headers["Authorization"], "Bearer " + self.key)
            self.assertEqual(req.headers["User-Agent"], "ReSTAgent/1.0")
            if str(req.url) == mp.USAGE:
                return httpx.Response(200, json={"usage": {k:{"status":"ok"} for k in ("rolling","weekly","monthly")}})
            self.assertEqual(str(req.url), mp.BASE + "/chat/completions")
            p = json.loads(req.content)
            self.assertEqual(p["model"], mp.FLASH)
            usage = {"prompt_tokens": 10, "completion_tokens": 5, "opencode": {"billing_source": "go"}}
            if p["stream"]:
                chunks = [{"choices":[{"delta":{"reasoning_content":"not JSON"}}]},
                          {"choices":[{"delta":{"content":"{}"},"finish_reason":"stop"}]},
                          {"choices":[],"usage":usage}]
                return httpx.Response(200, text="".join("data: " + json.dumps(x) + "\n\n" for x in chunks) + "data: [DONE]\n\n")
            return httpx.Response(200, json={"choices":[{"message":{"content":"{}","reasoning_content":"not JSON"},"finish_reason":"stop"}],"usage":usage})

        with patch.object(mp.httpx, "Client", side_effect=lambda **kw: original(**kw, transport=httpx.MockTransport(handler))):
            c = mp.ManagedClient(self.effective())
            msg = [{"role":"user","content":"校对"}]
            self.assertEqual(c.chat(msg, mp.FLASH), "{}")
            out = []
            self.assertEqual(c.chat(msg, mp.FLASH, stream=True, on_delta=out.append), "{}")
            self.assertEqual(out, ["{}"])
            self.assertEqual(c.usage["calls"], 2)
            self.assertEqual(len({r.headers["x-opencode-session"] for r in events}), 1)
            self.assertFalse(mp.ManagedClient(self.effective(), "vision_api").available())
            with self.assertRaises(mp.llm.LLMError):
                c.chat(msg, "unapproved-model")
        self.assertEqual(len(events), 4)

    def test_quota_stops_before_model_call(self):
        original = httpx.Client
        def handler(req):
            self.assertEqual(str(req.url), mp.USAGE)
            return httpx.Response(200, json={"usage":{k:{"status":"rate-limited"} for k in ("rolling","weekly","monthly")}})
        with patch.object(mp.httpx, "Client", side_effect=lambda **kw: original(**kw, transport=httpx.MockTransport(handler))):
            with self.assertRaisesRegex(mp.llm.LLMError, "额度"):
                mp.ManagedClient(self.effective()).chat([{"role":"user","content":"测试"}], mp.FLASH)


if __name__ == "__main__":
    unittest.main()
