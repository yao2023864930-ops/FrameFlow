from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import BaseModel, Field, field_validator


PROMPT_VERSION = "m5-v1"
RULES_VERSION = "culling-v1"


class AIResultModel(BaseModel):
    risk_level: str = "LOW"
    risk_types: list[str] = Field(default_factory=list)
    scene: str = "other"
    technical_score: float = 50.0
    confidence: float = 0.5
    reasoning: str = ""
    recommendation: str = "REVIEW"

    @field_validator("risk_level")
    @classmethod
    def _risk(cls, value: str) -> str:
        value = value.upper()
        if value not in {"NONE", "LOW", "MEDIUM", "HIGH"}:
            return "LOW"
        return value

    @field_validator("recommendation")
    @classmethod
    def _recommendation(cls, value: str) -> str:
        value = value.upper()
        if value not in {"KEEP", "REVIEW", "REJECT"}:
            return "REVIEW"
        return value

    @field_validator("confidence")
    @classmethod
    def _confidence(cls, value: float) -> float:
        return max(0.0, min(1.0, float(value)))

    @field_validator("technical_score")
    @classmethod
    def _score(cls, value: float) -> float:
        return max(0.0, min(100.0, float(value)))


@dataclass(slots=True)
class AIResult:
    result: AIResultModel
    input_tokens: int = 0
    output_tokens: int = 0
    raw_content: str = ""


class AIProviderError(Exception):
    pass


class VisionProvider(Protocol):
    name: str
    model: str

    def analyze_photo(
        self,
        image_bytes: bytes,
        photo_ref: str,
        cancel_event: threading.Event | None = None,
    ) -> AIResult:
        ...


PROMPT = """You are a senior photo culling assistant. Analyze only the supplied low-resolution preview.
Return ONE JSON object and nothing else. Keys:
{
  "risk_level": "NONE|LOW|MEDIUM|HIGH",
  "risk_types": ["blur"|"motion_blur"|"overexposed"|"underexposed"|"closed_eyes"|"obstruction"|"composition"|"other"],
  "scene": "stage|group_portrait|sports|indoor_event|outdoor_event|closeup|landscape|other",
  "technical_score": 0-100,
  "confidence": 0-1,
  "reasoning": "short Chinese explanation, <=120 characters",
  "recommendation": "KEEP|REVIEW|REJECT"
}
Rules:
- Do not identify people, do not guess names, GPS or locations.
- Slow shutter, shallow depth of field, high ISO, backlight and off-center composition are not automatically defects.
- Only flag clear technical defects; use REVIEW/LOW confidence when uncertain.
- recommendation is only a suggestion; a human makes the final decision.
"""


def parse_json_content(content: str) -> AIResultModel:
    text = content.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AIProviderError(f"invalid JSON response: {exc}") from exc
    try:
        return AIResultModel.model_validate(payload)
    except Exception as exc:
        raise AIProviderError(f"invalid AI result schema: {exc}") from exc


class DeepSeekProvider:
    name = "deepseek"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-flash",
        timeout: float = 90.0,
    ):
        if not api_key:
            raise AIProviderError("DeepSeek API key is missing")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def _payload(self, image_bytes: bytes, photo_ref: str, use_json_mode: bool) -> dict:
        import base64

        data_url = "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": f"{PROMPT}\nInternal photo reference: {photo_ref}"},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            "temperature": 0.1,
            "max_tokens": 700,
        }
        if use_json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def analyze_photo(
        self,
        image_bytes: bytes,
        photo_ref: str,
        cancel_event: threading.Event | None = None,
    ) -> AIResult:
        if cancel_event is not None and cancel_event.is_set():
            raise AIProviderError("cancelled")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_error: Exception | None = None
        for attempt, use_json_mode in enumerate((True, False)):
            if cancel_event is not None and cancel_event.is_set():
                raise AIProviderError("cancelled")
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    response = client.post(
                        f"{self.base_url}/chat/completions",
                        headers=headers,
                        json=self._payload(image_bytes, photo_ref, use_json_mode),
                    )
                if response.status_code in {429, 500, 502, 503, 504}:
                    raise AIProviderError(f"provider HTTP {response.status_code}")
                if response.status_code == 400 and use_json_mode:
                    raise AIProviderError("JSON mode rejected")
                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"].get("content") or ""
                result = parse_json_content(content)
                usage = data.get("usage") or {}
                return AIResult(
                    result=result,
                    input_tokens=int(usage.get("prompt_tokens") or 0),
                    output_tokens=int(usage.get("completion_tokens") or 0),
                    raw_content=content,
                )
            except AIProviderError as exc:
                last_error = exc
                if "HTTP 4" in str(exc) and "429" not in str(exc):
                    continue
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                last_error = exc
            if cancel_event is not None and cancel_event.is_set():
                raise AIProviderError("cancelled")
        raise AIProviderError(str(last_error) if last_error else "unknown provider error")
