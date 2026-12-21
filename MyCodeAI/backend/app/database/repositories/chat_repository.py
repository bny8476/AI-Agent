import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.app.database.models import Conversation, Message, MessageBranch


class ChatRepository:
    """Data-access layer for persistent conversations and messages."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def create_conversation(
        self,
        title: str = "New Chat",
        mode: str = "chat",
        project_id: Optional[str] = None,
        user_id: str = "local-user",
    ) -> Conversation:
        conv = Conversation(
            conversation_id=str(uuid.uuid4())[:12],
            project_id=project_id,
            user_id=user_id,
            mode=mode,
            title=title.strip() or "New Chat",
        )
        self._db.add(conv)
        self._db.commit()
        self._db.refresh(conv)
        return conv

    def list_conversations(
        self, user_id: str, include_archived: bool = False
    ) -> List[Conversation]:
        query = self._db.query(Conversation).filter(Conversation.user_id == user_id)
        if not include_archived:
            query = query.filter(Conversation.archived.is_(False))
        return query.order_by(Conversation.pinned.desc(), Conversation.updated_at.desc()).all()

    def get_conversation(
        self, conversation_id: str, user_id: Optional[str] = None
    ) -> Optional[Conversation]:
        query = self._db.query(Conversation).filter(
            Conversation.conversation_id == conversation_id
        )
        if user_id is not None:
            query = query.filter(Conversation.user_id == user_id)
        return query.first()

    def update_conversation(
        self,
        conversation_id: str,
        *,
        user_id: Optional[str] = None,
        title: Optional[str] = None,
        archived: Optional[bool] = None,
        pinned: Optional[bool] = None,
    ) -> Optional[Conversation]:
        conv = self.get_conversation(conversation_id, user_id=user_id)
        if conv is None:
            return None
        if title is not None:
            conv.title = title.strip() or conv.title
        if archived is not None:
            conv.archived = archived
        if pinned is not None:
            conv.pinned = pinned
        conv.updated_at = datetime.now(timezone.utc)
        self._db.commit()
        self._db.refresh(conv)
        return conv

    def delete_conversation(
        self, conversation_id: str, user_id: Optional[str] = None
    ) -> bool:
        conv = self.get_conversation(conversation_id, user_id=user_id)
        if conv is None:
            return False
        msg_ids = [
            row[0]
            for row in self._db.query(Message.message_id)
            .filter(Message.conversation_id == conversation_id)
            .all()
        ]
        if msg_ids:
            self._db.query(MessageBranch).filter(MessageBranch.message_id.in_(msg_ids)).delete(
                synchronize_session=False
            )
        self._db.delete(conv)
        self._db.commit()
        return True

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        model: Optional[str] = None,
        user_id: Optional[str] = None,
        sources: Optional[List[Dict[str, Any]]] = None,
        rag_used: Optional[bool] = None,
        web_search_used: Optional[bool] = None,
        rag_mode: Optional[str] = None,
    ) -> Optional[Message]:
        conv = self.get_conversation(conversation_id, user_id=user_id)
        if conv is None:
            return None
        msg = Message(
            message_id=str(uuid.uuid4())[:12],
            conversation_id=conversation_id,
            role=role,
            content=content,
            model=model,
            sources_json=json.dumps(sources) if sources else None,
            rag_used=rag_used,
            web_search_used=web_search_used,
            rag_mode=rag_mode,
        )
        conv.updated_at = datetime.now(timezone.utc)
        self._db.add(msg)
        self._db.commit()
        self._db.refresh(msg)
        return msg

    def list_messages(self, conversation_id: str) -> List[Message]:
        return (
            self._db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.message_id.asc())
            .all()
        )

    def update_message_feedback(
        self,
        conversation_id: str,
        message_id: str,
        rating: Optional[str],
        user_id: Optional[str] = None,
    ) -> Optional[Message]:
        conv = self.get_conversation(conversation_id, user_id=user_id)
        if conv is None:
            return None
        msg = (
            self._db.query(Message)
            .filter(
                Message.conversation_id == conversation_id,
                Message.message_id == message_id,
            )
            .first()
        )
        if msg is None:
            return None
        msg.rating = rating
        self._db.commit()
        self._db.refresh(msg)
        return msg

    def edit_user_message_and_truncate(
        self,
        conversation_id: str,
        message_id: str,
        content: str,
        user_id: Optional[str] = None,
    ) -> tuple[Optional[Message], str]:
        conv = self.get_conversation(conversation_id, user_id=user_id)
        if conv is None:
            return None, "not_found"
        ordered = self.list_messages(conversation_id)
        target_idx = next(
            (i for i, m in enumerate(ordered) if m.message_id == message_id),
            -1,
        )
        if target_idx == -1:
            return None, "not_found"
        target = ordered[target_idx]
        if target.role != "user":
            return None, "not_user"
        try:
            target.content = content
            later_ids = [later.message_id for later in ordered[target_idx + 1 :]]
            if later_ids:
                self._db.query(MessageBranch).filter(
                    MessageBranch.message_id.in_(later_ids)
                ).delete(synchronize_session=False)
            for later in ordered[target_idx + 1 :]:
                self._db.delete(later)
            conv.updated_at = datetime.now(timezone.utc)
            self._db.commit()
            self._db.refresh(target)
            return target, "ok"
        except Exception:
            self._db.rollback()
            raise
