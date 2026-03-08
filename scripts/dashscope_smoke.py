#!/usr/bin/env python3
import json
import os
import sys

import httpx


BASE_URL = os.getenv("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
API_KEY = os.getenv("LLM_API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.5-35b-a3b")
EMBED_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-v4")



def check_env() -> None:
    if not API_KEY:
        print("LLM_API_KEY is required", file=sys.stderr)
        sys.exit(1)



def chat_smoke(client: httpx.Client) -> None:
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": "Return JSON only."},
            {"role": "user", "content": '{"ok": true, "msg": "ping"}'},
        ],
        "temperature": 0,
    }
    resp = client.post(f"{BASE_URL}/chat/completions", json=payload)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    print("chat content:", content[:180])



def embedding_smoke(client: httpx.Client) -> None:
    payload = {
        "model": EMBED_MODEL,
        "input": "module not found error during pip install",
    }
    resp = client.post(f"{BASE_URL}/embeddings", json=payload)
    resp.raise_for_status()
    data = resp.json()["data"][0]["embedding"]
    print("embedding dimension:", len(data))



def main() -> None:
    check_env()
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}

    with httpx.Client(headers=headers, timeout=30) as client:
        chat_smoke(client)
        embedding_smoke(client)

    print(json.dumps({"status": "ok", "base_url": BASE_URL}, ensure_ascii=False))


if __name__ == "__main__":
    main()
