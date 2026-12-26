"""Tests of the Ollama client against a fake server."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ocr_ollama  # noqa: E402
from fakes import FakeOllama  # noqa: E402


class BaseUrlTest(unittest.TestCase):
    def test_rules(self):
        cases = {
            "": "http://127.0.0.1:11434",
            "0.0.0.0": "http://127.0.0.1:11434",
            "0.0.0.0:11500": "http://127.0.0.1:11500",
            "example.org": "http://example.org:11434",
            "http://example.org": "http://example.org:80",
            "https://example.org/": "https://example.org:443",
            "http://[::1]:9000": "http://[::1]:9000",
            "  127.0.0.1:1234  ": "http://127.0.0.1:1234",
        }
        for value, expected in cases.items():
            with self.subTest(value=value), mock.patch.dict(os.environ, {"OLLAMA_HOST": value}):
                self.assertEqual(ocr_ollama.base_url(), expected)

    def test_explicit_host_wins(self):
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "a:1"}):
            self.assertEqual(ocr_ollama.base_url("b:2"), "http://b:2")


class ClientTest(unittest.TestCase):
    def test_list_models_sorted_unique(self):
        with FakeOllama(models=["b:1", "A:2", "b:1"]) as server:
            self.assertEqual(ocr_ollama.list_models(host=server.url), ["A:2", "b:1"])

    def test_generate_payload(self):
        with FakeOllama(responses=["answer"]) as server:
            text = ocr_ollama.generate("m:1", "invite", schema={"type": "object"}, num_ctx=8192,
                                       num_predict=100, host=server.url)
            payload = server.requests[0]
        self.assertEqual(text, "answer")
        self.assertEqual(payload, {"model": "m:1", "prompt": "invite", "stream": False, "think": False,
                                   "options": {"temperature": 0, "num_predict": 100, "num_ctx": 8192},
                                   "format": {"type": "object"}})

    def test_think_retry_only_for_think_errors(self):
        with FakeOllama(responses=[(400, '"think" is not supported'), "ok"]) as server:
            self.assertEqual(ocr_ollama.generate("m", "p", host=server.url), "ok")
        with FakeOllama(responses=[(400, "invalid model name")]) as server:
            with self.assertRaises(ocr_ollama.OllamaError) as caught:
                ocr_ollama.generate("m", "p", host=server.url)
            self.assertEqual(caught.exception.status, 400)
            self.assertEqual(len(server.requests), 1)

    def test_http_error_message(self):
        with FakeOllama(responses=[(500, "model requires more system memory")]) as server:
            with self.assertRaises(ocr_ollama.OllamaError) as caught:
                ocr_ollama.generate("m", "p", host=server.url)
        self.assertEqual(caught.exception.status, 500)
        self.assertIn("more system memory", str(caught.exception))

    def test_cloud_models_are_not_listed(self):
        tags = [{"name": "gemma3:4b"}, {"name": "gpt-oss:120b-cloud", "remote_host": "https://ollama.com:443",
                                          "remote_model": "gpt-oss:120b"}, {"name": "x:7b-cloud"}]
        with FakeOllama(tags=tags) as server:
            self.assertEqual(ocr_ollama.list_models(host=server.url), ["gemma3:4b"])

    def test_model_details(self):
        tags = [{"name": "gemma3:4b", "size": 3350272403,
                 "details": {"parameter_size": "3.9B", "families": ["gemma3", "clip"]}},
                {"name": "glm-ocr:latest", "details": {"parameter_size": "891.14M", "family": "glm4"}},
                {"name": "odd:1b", "details": {"parameter_size": "huge"}}, {"name": "bare:1b"}]
        with FakeOllama(tags=tags) as server:
            details = ocr_ollama.list_model_details(host=server.url)
        self.assertEqual(details, [
            {"name": "bare:1b", "parameters": None, "families": [], "size": None},
            {"name": "gemma3:4b", "parameters": 3.9, "families": ["gemma3", "clip"], "size": 3350272403},
            {"name": "glm-ocr:latest", "parameters": 0.891, "families": ["glm4"], "size": None},
            {"name": "odd:1b", "parameters": None, "families": [], "size": None},
        ])

    def test_describe_model(self):
        def kind(name, parameters=3.0, families=()):
            return ocr_ollama.describe_model({"name": name, "parameters": parameters, "families": list(families)})[0]

        self.assertEqual(kind("gemma3:4b", 3.9, ["gemma3", "clip"]), "general")  # can see images, but general
        self.assertEqual(kind("llama3.2:3b"), "general")
        self.assertEqual(kind("tulu3:8b", 8.0), "general")
        self.assertEqual(kind("unknown-size:latest", None), "general")
        for name in ("qwen2.5-coder:7b", "deepcoder:14b", "starcoder:1b", "codellama:7b", "deepseek-coder:6.7b"):
            self.assertEqual(kind(name), "code", name)
        self.assertEqual(kind("glm-ocr:latest", 0.9), "vision")
        self.assertEqual(kind("lfm3-vl:2b", 1.7), "vision")
        self.assertEqual(kind("functiongemma:latest", 0.27), "tool")
        self.assertEqual(kind("reader-lm:0.5b", 0.5), "tool")
        self.assertEqual(kind("nomic-embed-text:latest", 0.1), "embedding")
        self.assertEqual(kind("my-model:1b", 0.3, ["nomic-bert"]), "embedding")
        self.assertEqual(kind("lfm2.5-thinking:1.2b", 1.2), "reasoning")
        self.assertEqual(kind("qwen3:0.6b", 0.75), "small")

    def test_truncated_answer(self):
        with FakeOllama(responses=[FakeOllama.TRUNCATED]) as server:
            with self.assertRaisesRegex(ocr_ollama.OllamaError, "Incomplete"):
                ocr_ollama.generate("m", "p", host=server.url)

    def test_malformed_host(self):
        with self.assertRaises(ocr_ollama.OllamaError):
            ocr_ollama.list_models(host="http://[::1", timeout=2)

    def test_unreachable(self):
        with self.assertRaises(ocr_ollama.OllamaError) as caught:
            ocr_ollama.list_models(host="http://127.0.0.1:9", timeout=2)
        self.assertIsNone(caught.exception.status)
        self.assertIn("cannot be reached", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
