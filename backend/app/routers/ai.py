from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.rbac import ActorContext, get_current_actor
from app.schemas import AiChatRequest, AiChatResponse
from app.services.llm_assistant import ask_energy_assistant

router = APIRouter(prefix="/ai", tags=["AI Assistant"])


@router.post("/chat", response_model=AiChatResponse)
def chat_with_assistant(
    payload: AiChatRequest,
    db: Session = Depends(get_db),
    _actor: ActorContext = Depends(get_current_actor),
) -> AiChatResponse:
    return ask_energy_assistant(
        db=db,
        message=payload.message,
        office_id=payload.office_id,
        region_id=payload.region_id,
    )
