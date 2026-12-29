from __future__ import annotations

# pyrefly: ignore [missing-import]
from fastapi import HTTPException
import logging
import time
import json
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from typing import List

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_rag_search():
    from src.rag.sementic import SemanticSearch

    reranker = None
    if os.getenv("RAG_RERANKER_ENABLED", "false").strip().lower() in {"1", "true", "yes"}:
        from src.rag.sementic import CrossEncoderReranker

        reranker = CrossEncoderReranker(
            os.getenv("RAG_RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
            device=os.getenv("RAG_RERANKER_DEVICE", "cpu"),
        )
    return SemanticSearch(reranker=reranker)


def _retrieve_handbook_context(query: str) -> tuple[str | None, bool]:
    cleaned = query.strip()
    if len(cleaned) < 3:
        return None, False
    has_handbook_terms = bool(
        re.search(
            r"\b(yojana|scheme\w*|bima|kisan|pension\w*|subsid\w*|portal\w*|appl\w*|eligibility|benefit\w*|certificate|ration|scholarship|PMFBY|PMFME)\b"
            r"|योजना|बीमा|पेंशन|अनुदान|पात्रता|लाभ|आवेदन|प्रमाण",
            cleaned,
            re.IGNORECASE,
        )
    )
    has_acronym = bool(re.search(r"\b[A-Z][A-Z0-9-]{2,}\b", cleaned))
    explicit_handbook = has_handbook_terms or has_acronym
    if os.getenv("RAG_ENABLED", "true").strip().lower() in {"0", "false", "no"}:
        if explicit_handbook:
            logger.warning("Handbook query received while RAG_ENABLED is disabled")
        return None, explicit_handbook

    min_score = float(os.getenv("RAG_MIN_DENSE_SCORE", "0.58"))
    try:
        from src.rag.sementic import understand_query

        search = _get_rag_search()
        understanding = understand_query(cleaned, search._parents)
        t_rag = time.perf_counter()
        top_k = int(os.getenv("RAG_TOP_K", "3"))
        max_ctx_chars = int(os.getenv("RAG_MAX_CONTEXT_CHARS", "6500"))
        results = search.search(
            cleaned,
            limit=top_k,
            mode=os.getenv("RAG_RETRIEVAL_MODE", "hybrid"),
        )
        valid_results = [
            r for r in results
            if "dense_score" not in r or float(r["dense_score"]) >= min_score
        ]
        if not valid_results:
            top_score = max((float(r.get("dense_score", 0.0)) for r in results), default=0.0)
            logger.info(
                "RAG skipped (top dense_score=%.3f < %.3f) intent=%s language=%s",
                top_score, min_score, understanding["intent"], understanding["language"],
            )
            return None, explicit_handbook
        top_score = max((float(r.get("dense_score", 0.0)) for r in valid_results), default=0.0)
        logger.info(
            "RAG matched %d scheme(s) (top dense_score=%.3f >= %.3f) intent=%s language=%s",
            len(valid_results), top_score, min_score, understanding["intent"], understanding["language"],
        )
        try:
            context = search.format_context(valid_results, max_chars=max_ctx_chars)
        except TypeError:
            context = search.format_context(valid_results)
        logger.info("RAG context built chars=%d rag_ms=%.1f", len(context or ""), (time.perf_counter() - t_rag) * 1000)
        return (context or None), True
    except Exception:
        logger.exception("Handbook retrieval failed for chat query")
        return None, explicit_handbook
from sqlalchemy.orm import Session
from src.ai.gemini import generate_response
from src.users.models import User
from src.chat.models import Conversation, ChatMessage
from .schemas import (
    ChatRequest,
    ChatResponse,
    ConversationSummary,
    ConversationDetail,
    ChatMessageSchema,
)
from .prompt import SYSTEM_PROMPT


def format_message(m: ChatMessage) -> ChatMessageSchema:
    created_at = m.created_at or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    ts = created_at.isoformat()
    rec = None
    if m.recommendation_json:
        try:
            rec = json.loads(m.recommendation_json)
        except Exception:
            rec = None
    return ChatMessageSchema(
        id=str(m.id),
        role=m.role,
        type=m.message_type or "text",
        text=m.text,
        textHindi=m.text_hindi,
        imageFile=m.image_file,
        recommendation=rec,
        timestamp=ts,
    )


def generate_title(first_message: str) -> str:
    cleaned = first_message.strip()
    if not cleaned:
        return "New Consultation"
    if len(cleaned) <= 35:
        return cleaned
    return cleaned[:32].rstrip() + "..."


def get_conversations(db: Session, current_user: User) -> List[ConversationSummary]:
    conversations = (
        db.query(Conversation)
        .filter(Conversation.user_id == current_user.id)
        .order_by(Conversation.updated_at.desc())
        .all()
    )
    return conversations


def get_conversation(db: Session, conversation_id: int, current_user: User) -> ConversationDetail:
    conv = (
        db.query(Conversation)
        .filter(Conversation.id == conversation_id, Conversation.user_id == current_user.id)
        .first()
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    messages = [format_message(m) for m in conv.messages]
    return ConversationDetail(
        id=conv.id,
        title=conv.title,
        messages=messages
    )


def delete_conversation(db: Session, conversation_id: int, current_user: User):
    conv = (
        db.query(Conversation)
        .filter(Conversation.id == conversation_id, Conversation.user_id == current_user.id)
        .first()
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    db.delete(conv)
    db.commit()
    return {"message": "Conversation deleted successfully"}


def chat_with_ai(db: Session, data: ChatRequest, current_user: User) -> ChatResponse:
    if data.conversation_id:
        conv = (
            db.query(Conversation)
            .filter(Conversation.id == data.conversation_id, Conversation.user_id == current_user.id)
            .first()
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        title = generate_title(data.message)
        conv = Conversation(
            user_id=current_user.id,
            title=title,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

    history_messages = list(conv.messages)

    msg_type = "image" if data.image_file else "text"
    user_msg = ChatMessage(
        conversation_id=conv.id,
        role="user",
        message_type=msg_type,
        text=data.message,
        image_file=data.image_file,
        created_at=datetime.utcnow(),
    )
    db.add(user_msg)
    db.commit()

    try:
        rag_context, handbook_query = _retrieve_handbook_context(data.message)
        response_text = generate_response(
            SYSTEM_PROMPT,
            data.message,
            history=history_messages,
            rag_context=rag_context,
            handbook_query=handbook_query,
        )
    except Exception as e:
        logger.exception("Gemini API Error occurred during conversation: %s", e)
        response_text = "I am having trouble connecting to the AI field assistant model right now. Please try again."

    ai_msg = ChatMessage(
        conversation_id=conv.id,
        role="ai",
        message_type="text",
        text=response_text,
        created_at=datetime.utcnow(),
    )
    db.add(ai_msg)
    conv.updated_at = datetime.utcnow()
    db.commit()

    db.refresh(conv)
    all_messages = [format_message(m) for m in conv.messages]

    return ChatResponse(
        reply=response_text,
        conversation_id=conv.id,
        title=conv.title,
        messages=all_messages,
    )
