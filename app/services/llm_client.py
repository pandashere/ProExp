import json
import re
from typing import Any

import httpx

from app.config import Settings
from app.schemas import MemoryCard, SessionContext
from app.services.preprocessor import heuristic_card


class LLMExtractor:
    def __init__(self, settings: Settings):
        self.settings = settings

    def extract_memory_card(self, context: SessionContext, clues: dict) -> tuple[MemoryCard, list[str]]:
        notes: list[str] = []
        if not self.settings.llm_api_key:
            notes.append("llm_api_key not configured, fallback to heuristic extraction")
            return heuristic_card(clues), notes

        system_prompt = (
            "You are a strict JSON information extractor for engineering memory cards. "
            "Extract title, solutions (what worked), trouble_shooting (observations and debugging notes), "
            "Only output JSON object matching the schema exactly."
        )

        schema_hint = {
            "title": "string",
            "solutions": "string — what worked, the solution",
            "trouble_shooting": "string — key observations, errors seen, debugging notes",
            "applicability": ["string"],
            "anti_patterns": ["string"],
            "confidence": 0.0,
        }

        user_prompt = {
            "task": "Create a concise engineering memory card from clues.",
            "rules": [
                "Use concrete steps tied to observed tool traces/errors",
                "Keep title <= 80 chars",
                "confidence must be 0.0-1.0",
                "Return pure JSON without markdown"
            ],
            "schema": schema_hint,
            "context": {
                "tenant_id": context.tenant_id,
                "user_id": context.user_id,
                "project_id": context.project_id,
                "session_id": context.session_id,
            },
            "clues": clues,
        }

        try:
            raw_content = self._chat(system_prompt=system_prompt, user_payload=user_prompt)
            data = self._parse_json_object(raw_content)
            card = self._to_card(data)
            notes.append("llm extraction used")
            return card, notes
        except Exception as exc:  # noqa: BLE001
            notes.append(f"llm extraction failed: {exc}")
            notes.append("fallback to heuristic extraction")
            return heuristic_card(clues), notes

    def _chat(self, system_prompt: str, user_payload: dict[str, Any]) -> str:
        base = self.settings.llm_base_url.rstrip("/")
        url = f"{base}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "temperature": 0.1,
        }

        with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        choices = data.get("choices", [])
        if not choices:
            raise ValueError("empty completion choices")
        message = choices[0].get("message", {})
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty completion content")
        return content

    @staticmethod
    def _parse_json_object(content: str) -> dict[str, Any]:
        stripped = content.strip()
        if stripped.startswith("```"):
            stripped = re.sub(r"^```(?:json)?\n", "", stripped)
            stripped = re.sub(r"\n```$", "", stripped)

        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        match = re.search(r"\{.*\}", stripped, flags=re.DOTALL)
        if not match:
            raise ValueError("no JSON object found")
        parsed = json.loads(match.group(0))
        if not isinstance(parsed, dict):
            raise ValueError("JSON root is not object")
        return parsed

    @staticmethod
    def _to_card(data: dict[str, Any]) -> MemoryCard:
        def ensure_list(v: Any) -> list[str]:
            if isinstance(v, list):
                return [str(x).strip() for x in v if str(x).strip()]
            if isinstance(v, str) and v.strip():
                return [v.strip()]
            return []

        confidence = data.get("confidence", 0.5)
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = 0.5
        confidence = max(0.0, min(1.0, confidence))

        return MemoryCard(
            title=str(data.get("title", "Untitled memory")).strip()[:160],
            solutions=str(data.get("solutions", "")).strip() or "",
            trouble_shooting=str(data.get("trouble_shooting", "")).strip() or "",
            applicability=ensure_list(data.get("applicability"))[:8],
            anti_patterns=ensure_list(data.get("anti_patterns"))[:8],
            confidence=confidence,
        )
