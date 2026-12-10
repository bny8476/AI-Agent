import json
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app.auth.dependencies import get_current_user
from backend.app.database.connection import get_db
from backend.app.database.models import User
from backend.app.database.repositories.chat_repository import ChatRepository

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


class ConversationCreate(BaseModel):
    title: str = "New Chat"
    mode: str = "chat"
    project_id: Optional[str] = None


class ConversationUpdate(BaseModel):
    title: Optional[str] = None
    archived: Optional[bool] = None
    pinned: Optional[bool] = None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    conversation_id: str
    project_id: Optional[str] = None
    user_id: str
    mode: str
    title: str
    archived: bool
    pinned: bool = False
    created_at: datetime
    updated_at: datetime


class MessageCreate(BaseModel):
    role: str
    content: str
    model: Optional[str] = None
    sources: Optional[List[Dict[str, Any]]] = None
    rag_used: Optional[bool] = None
    web_search_used: Optional[bool] = None
    rag_mode: Optional[str] = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    message_id: str
    conversation_id: str
    role: str
    content: str
    model: Optional[str] = None
    sources: Optional[List[Dict[str, Any]]] = None
    rag_used: Optional[bool] = None
    web_search_used: Optional[bool] = None
    rag_mode: Optional[str] = None
    rating: Optional[Literal["up", "down"]] = None
    created_at: datetime


def _to_message_out(msg: object) -> MessageOut:
    sources_val: Optional[List[Dict[str, Any]]] = None
    raw_sources = getattr(msg, "sources_json", None)
    if isinstance(raw_sources, str) and raw_sources:
        try:
            parsed = json.loads(raw_sources)
            if isinstance(parsed, list):
                sources_val = parsed
        except json.JSONDecodeError:
            sources_val = None
    return MessageOut(
        message_id=getattr(msg, "message_id"),
        conversation_id=getattr(msg, "conversation_id"),
        role=getattr(msg, "role"),
        content=getattr(msg, "content"),
        model=getattr(msg, "model", None),
        sources=sources_val,
        rag_used=getattr(msg, "rag_used", None),
        web_search_used=getattr(msg, "web_search_used", None),
        rag_mode=getattr(msg, "rag_mode", None),
        rating=getattr(msg, "rating", None),
        created_at=getattr(msg, "created_at"),
    )


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationOut:
    repo = ChatRepository(db)
    return repo.create_conversation(
        title=payload.title,
        mode=payload.mode,
        project_id=payload.project_id,
        user_id=current_user.user_id,
    )


@router.get("", response_model=List[ConversationOut])
def list_conversations(
    include_archived: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ConversationOut]:
    repo = ChatRepository(db)
    return repo.list_conversations(
        user_id=current_user.user_id,
        include_archived=include_archived,
    )


@router.get("/{conversation_id}", response_model=ConversationOut)
def get_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationOut:
    repo = ChatRepository(db)
    conv = repo.get_conversation(conversation_id, user_id=current_user.user_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@router.patch("/{conversation_id}", response_model=ConversationOut)
def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationOut:
    repo = ChatRepository(db)
    conv = repo.update_conversation(
        conversation_id,
        user_id=current_user.user_id,
        title=payload.title,
        archived=payload.archived,
        pinned=payload.pinned,
    )
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    repo = ChatRepository(db)
    if not repo.delete_conversation(conversation_id, user_id=current_user.user_id):
        raise HTTPException(status_code=404, detail="Conversation not found")


@router.post(
    "/{conversation_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
)
def add_message(
    conversation_id: str,
    payload: MessageCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageOut:
    repo = ChatRepository(db)
    msg = repo.add_message(
        conversation_id=conversation_id,
        role=payload.role,
        content=payload.content,
        model=payload.model,
        user_id=current_user.user_id,
        sources=payload.sources,
        rag_used=payload.rag_used,
        web_search_used=payload.web_search_used,
        rag_mode=payload.rag_mode,
    )
    if msg is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return _to_message_out(msg)


@router.get("/{conversation_id}/messages", response_model=List[MessageOut])
def list_messages(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[MessageOut]:
    repo = ChatRepository(db)
    if repo.get_conversation(conversation_id, user_id=current_user.user_id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return [_to_message_out(m) for m in repo.list_messages(conversation_id)]


class MessageFeedbackUpdate(BaseModel):
    rating: Optional[Literal["up", "down"]] = None


@router.patch(
    "/{conversation_id}/messages/{message_id}/feedback",
    response_model=MessageOut,
)
def update_message_feedback(
    conversation_id: str,
    message_id: str,
    payload: MessageFeedbackUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageOut:
    repo = ChatRepository(db)
    msg = repo.update_message_feedback(
        conversation_id=conversation_id,
        message_id=message_id,
        rating=payload.rating,
        user_id=current_user.user_id,
    )
    if msg is None:
        raise HTTPException(status_code=404, detail="Message not found")
    return _to_message_out(msg)


class MessageEditUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=32000)


@router.patch(
    "/{conversation_id}/messages/{message_id}",
    response_model=MessageOut,
)
def edit_message(
    conversation_id: str,
    message_id: str,
    payload: MessageEditUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageOut:
    cleaned = payload.content.strip()
    if not cleaned:
        raise HTTPException(status_code=422, detail="Message content cannot be empty")
    repo = ChatRepository(db)
    msg, err = repo.edit_user_message_and_truncate(
        conversation_id=conversation_id,
        message_id=message_id,
        content=cleaned,
        user_id=current_user.user_id,
    )
    if err == "not_user":
        raise HTTPException(status_code=400, detail="Only user messages can be edited")
    if err == "not_found" or msg is None:
        raise HTTPException(status_code=404, detail="Message not found")
    return _to_message_out(msg)
