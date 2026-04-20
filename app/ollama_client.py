from __future__ import annotations

from typing import Dict, List
import httpx

from .config import settings


class OllamaError(Exception):
    pass


async def ollama_chat(messages: List[Dict[str, str]]) -> str:
    """
    Calls Ollama /api/chat and returns assistant content text.
    """
    url = f"{settings.ollama_base_url}/api/chat"

    payload = {
        "model": settings.ollama_model,
        "messages": messages,
        "stream": False,
    }

    # ✅ Timeout détaillé (connexion + lecture longue)
    timeout = httpx.Timeout(
        connect=10.0,   # temps pour établir connexion
        read=300.0,     # 5 minutes pour attendre la réponse du modèle
        write=60.0,
        pool=60.0,
    )

    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            r = await client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
    except httpx.ReadTimeout:
        raise OllamaError("Ollama request failed: ReadTimeout (model too slow or not responding)")
    except httpx.ConnectError:
        raise OllamaError("Ollama request failed: Cannot connect to Ollama server")
    except httpx.HTTPError as e:
        raise OllamaError(f"Ollama request failed: {repr(e)}")

    msg = (data.get("message") or {})
    content = msg.get("content")

    if not isinstance(content, str):
        raise OllamaError("Invalid Ollama response format")

    return content