"""Gọi model qua 9router (API tương thích OpenAI), chỉ dùng thư viện chuẩn."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Protocol

from .errors import LlmError

DEFAULT_BASE_URL = "http://localhost:20128/v1"
DEFAULT_MODEL = "csa"


class ChatClient(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class OpenAiCompatClient:
    """Một lần gọi /chat/completions, trả về nội dung văn bản của model."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> "OpenAiCompatClient":
        key = os.environ.get("TICKET_LLM_API_KEY", "")
        if not key:
            raise LlmError("Thiếu TICKET_LLM_API_KEY (đặt trong ~/.config/ticket-triage.env, không đưa vào repo)")
        return cls(
            os.environ.get("TICKET_LLM_BASE_URL", DEFAULT_BASE_URL),
            key,
            os.environ.get("TICKET_LLM_MODEL", DEFAULT_MODEL),
        )

    def complete(self, system: str, user: str) -> str:
        body = {
            "model": self.model,
            "stream": False,  # 9router trả SSE nếu không nói rõ, nên luôn đặt false
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            # không in header/khoá; chỉ mã lỗi và vài chục ký tự đầu của nội dung lỗi
            raise LlmError(f"Model trả HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LlmError(f"Không gọi được model: {exc}") from exc
        return parse_completion(raw)


def parse_completion(raw: str) -> str:
    """Lấy nội dung trả lời từ JSON thường, hoặc từ luồng SSE (các dòng `data: {...}`)."""
    text = raw.strip()
    if text.startswith("data:"):
        parts: list[str] = []
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            try:
                chunk = json.loads(line[5:].strip())
            except ValueError:
                continue
            for choice in chunk.get("choices", []):
                parts.append((choice.get("delta") or {}).get("content") or "")
        return "".join(parts)
    try:
        return json.loads(text)["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LlmError("Phản hồi của model không đúng định dạng chat completion") from exc
