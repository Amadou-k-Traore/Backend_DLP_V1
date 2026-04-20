from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from pathlib import Path
from typing import Dict, List, Optional

import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .auth import authenticate_user, create_access_token, decode_token
from .config import settings
from .database import policy_store
from .logger import Logger, LogContext
from .ollama_client import OllamaError, ollama_chat


class SuppressNoisyAccessLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(p in msg for p in ("OPTIONS /api/policy", "GET /api/policy"))

logging.getLogger("uvicorn.access").addFilter(SuppressNoisyAccessLogFilter())

app = FastAPI(title="Ollama Chat + DLP C1-C4", version="7.0.0")

def _parse_origins(value: str) -> List[str]:
    v = (value or "").strip()
    if v == "*" or v == "":
        return ["*"]
    return [x.strip() for x in v.split(",") if x.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_origins(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

logger = Logger(settings.log_dir, settings.log_file, flush_every=settings.flush_every)
UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

DLP_POLL_INTERVAL = 0.25
DLP_MAX_WAIT      = 30.0


class LoginIn(BaseModel):
    username: str = Field(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_]+$")
    password: str = Field(min_length=4, max_length=128)

class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"

class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    history: Optional[List[Dict[str, str]]] = None

class ChatOut(BaseModel):
    request_id: str
    response: str


def get_current_user(authorization: Optional[str] = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    username = decode_token(token)
    if not username:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return username


def _ctx_from_request(request_id: str, username: str, request: Optional[Request]) -> LogContext:
    client_ip  = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None
    return LogContext(
        request_id=request_id,
        username=username,
        client_ip=client_ip,
        user_agent=user_agent,
    )


def _user_upload_dir(username: str) -> Path:
    d = UPLOAD_DIR / username
    d.mkdir(parents=True, exist_ok=True)
    return d


def _validate_upload(kind: str, content_type: Optional[str]) -> None:
    ct = (content_type or "").strip().lower()
    if not ct:
        raise HTTPException(status_code=400, detail="Missing content-type")
    if kind == "image" and not ct.startswith("image/"):
        raise HTTPException(status_code=400, detail=f"Invalid image type: {ct}")
    if kind == "audio" and not ct.startswith("audio/"):
        raise HTTPException(status_code=400, detail=f"Invalid audio type: {ct}")


def _enforce_policy(username: str) -> None:
    p = policy_store.get_policy(username)
    if not p.is_blocked():
        return
    if p.action == "quarantine":
        msg = "Compte temporairement restreint : plusieurs tentatives detectees."
    elif p.action == "hard_block":
        msg = "Envoi bloque : donnee sensible detectee par le systeme DLP."
    else:
        msg = "Acces refuse : compte restreint."
    if p.reason:
        msg = f"{msg} (raison : {p.reason})"
    raise HTTPException(status_code=403, detail=msg)


async def _wait_for_dlp_decision(username: str, policy_level_before: int) -> None:
    """
    Attend la decision DTA avant d'envoyer a Ollama chat.

    Pipeline DLP C1-C4 :
      C1 — gemma3:4b classifie (sensible=false → STOP, 0 DB)
      C2 — gemma3:4b extrait les entites
      C3 — Fuzzy sur entites → blocage si match
      C4 — Jaccard sur entites → blocage si match
      N2 — Squelette → blocage si match
      N3 — Intent/NER → soft_block
      Si bloque → DTA ecrit PostgreSQL → Backend voit 403
      Ollama chat (llama3.1) ne recoit JAMAIS un message sensible
    """
    waited = 0.0
    while waited < DLP_MAX_WAIT:
        await asyncio.sleep(DLP_POLL_INTERVAL)
        waited += DLP_POLL_INTERVAL
        p = policy_store.get_policy(username)
        if p.is_blocked():
            if p.action == "quarantine":
                msg = "Compte temporairement restreint : plusieurs tentatives detectees."
            else:
                msg = "Envoi bloque : donnee sensible detectee par le systeme DLP."
            if p.reason:
                msg = f"{msg} (raison : {p.reason})"
            raise HTTPException(status_code=403, detail=msg)


@app.get("/api/health")
def health():
    return {
        "status":             "ok",
        "version":            "7.0.0",
        "ollama_base_url":    settings.ollama_base_url,
        "model":              settings.ollama_model,
        "log_dir":            str(settings.log_dir),
        "log_path":           str(settings.log_path()),
        "media_log_path":     str(settings.media_log_path()),
        "assistant_log_path": str(settings.assistant_log_path()),
        "upload_dir":         str(UPLOAD_DIR),
        "dlp_pipeline":       "C1(classify) → C2(extract) → C3(fuzzy) → C4(jaccard) → N2(skeleton) → N3(intent)",
        "dlp_llm_filter":     "gemma3:4b",
        "dlp_llm_engine":     "Ollama",
        "dlp_chat_model":     settings.ollama_model,
        "dlp_poll_interval":  DLP_POLL_INTERVAL,
        "dlp_max_wait":       DLP_MAX_WAIT,
        "pg": {
            "host": settings.pg_host,
            "port": settings.pg_port,
            "db":   settings.pg_db,
            "user": settings.pg_user,
        },
    }


@app.get("/api/ollama/health")
async def ollama_health():
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            r = await client.get(f"{settings.ollama_base_url}/api/tags")
            r.raise_for_status()
            models      = r.json().get("models", [])
            model_names = [m.get("name", "") for m in models]
            return {
                "status":             "ok",
                "models_count":       len(models),
                "chat_model":         settings.ollama_model,
                "chat_present":       any(settings.ollama_model in n for n in model_names),
                "filter_model":       "gemma3:4b",
                "filter_present":     any("gemma3" in n for n in model_names),
            }
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Ollama health failed: {repr(e)}")


@app.post("/api/login", response_model=LoginOut)
def login(payload: LoginIn):
    user = authenticate_user(payload.username, payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="Identifiants incorrects.")
    token = create_access_token(subject=user["username"])
    return LoginOut(access_token=token)


@app.get("/api/me")
def me(username: str = Depends(get_current_user)):
    return {"username": username}


@app.get("/api/policy")
def get_policy(username: str = Depends(get_current_user)):
    p = policy_store.get_policy(username)
    return {
        "username":         p.username,
        "action":           p.action,
        "policy_level":     p.policy_level,
        "blocked_until":    p.blocked_until.isoformat()    if p.blocked_until    else None,
        "quarantine_until": p.quarantine_until.isoformat() if p.quarantine_until else None,
        "strike_count":     p.strike_count,
        "first_strike_at":  p.first_strike_at.isoformat()  if p.first_strike_at  else None,
        "reason":           p.reason,
        "is_blocked":       p.is_blocked(),
    }


@app.post("/api/chat", response_model=ChatOut)
async def chat(payload: ChatIn, request: Request, username: str = Depends(get_current_user)):
    _enforce_policy(username)

    request_id = str(uuid.uuid4())
    ctx = _ctx_from_request(request_id, username, request)
    logger.log_user_input(ctx=ctx, text=payload.text, meta={"channel": "web_chat"})

    await _wait_for_dlp_decision(username, policy_level_before=0)

    messages: List[Dict[str, str]] = [
        {"role": "system", "content": "You are a helpful assistant. Respond clearly and safely."}
    ]

    _DLP_MARKERS = (
        "(Politique :", "(Acces refuse", "donnee sensible",
        "hard_block", "quarantine", "systeme DLP", "Envoi bloque",
    )

    if payload.history:
        for m in payload.history[-8:]:
            role    = m.get("role")
            content = m.get("content", "") or ""
            if role not in ("user", "assistant"):
                continue
            if not isinstance(content, str) or not content.strip():
                continue
            if any(marker.lower() in content.lower() for marker in _DLP_MARKERS):
                continue
            messages.append({"role": role, "content": content})

    messages.append({"role": "user", "content": payload.text})

    try:
        assistant_text = await ollama_chat(messages)
    except OllamaError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception:
        raise HTTPException(status_code=502, detail="Unexpected backend error")

    if settings.log_assistant_output:
        logger.log_assistant_output(
            ctx=ctx, text=assistant_text,
            meta={"model": settings.ollama_model},
        )

    return ChatOut(request_id=request_id, response=assistant_text)


@app.post("/api/upload/image")
async def upload_image(
    request: Request, file: UploadFile = File(...),
    username: str = Depends(get_current_user),
):
    _enforce_policy(username)
    _validate_upload("image", file.content_type)
    request_id = str(uuid.uuid4())
    ctx  = _ctx_from_request(request_id, username, request)
    dest = _user_upload_dir(username) / f"{request_id}_{file.filename}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    sha256 = logger.sha256_file(str(dest))
    logger.log_media_upload(
        ctx=ctx, kind="image", saved_path=str(dest),
        filename=file.filename or "", content_type=file.content_type or "",
        size=dest.stat().st_size, sha256=sha256,
    )
    return {"request_id": request_id, "status": "ok", "filename": file.filename}


@app.post("/api/upload/audio")
async def upload_audio(
    request: Request, file: UploadFile = File(...),
    username: str = Depends(get_current_user),
):
    _enforce_policy(username)
    _validate_upload("audio", file.content_type)
    request_id = str(uuid.uuid4())
    ctx  = _ctx_from_request(request_id, username, request)
    dest = _user_upload_dir(username) / f"{request_id}_{file.filename}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    sha256 = logger.sha256_file(str(dest))
    logger.log_media_upload(
        ctx=ctx, kind="audio", saved_path=str(dest),
        filename=file.filename or "", content_type=file.content_type or "",
        size=dest.stat().st_size, sha256=sha256,
    )
    return {"request_id": request_id, "status": "ok", "filename": file.filename}
