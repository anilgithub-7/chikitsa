from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select

from app.agent.confirmation import ConfirmationError, redeem, report
from app.agent.orchestrator import Orchestrator
from app.agent.tools import REGISTRY, ToolError, tools_for
from app.deps import CurrentScope, CurrentUser, DbSession, agent_limit
from app.models import Conversation, Message
from app.schemas import (
    AskIn, AskOut, ConfirmIn, ConfirmOut, ConversationDetailOut,
    ConversationOut, MessageOut, Page, ToolInfo, ToolListOut,
)

router = APIRouter(prefix="/api", tags=["agent"])


@router.post("/agent/ask/", response_model=AskOut, dependencies=[Depends(agent_limit)])
def ask(payload: AskIn, db: DbSession, user: CurrentUser, scope: CurrentScope) -> AskOut:
    """Ask the agent one question.

    Rate-limited because each call runs two classifier passes and at least one
    generation; without a limit one user can saturate the box.
    """
    conversation = _conversation(db, user, payload.conversation_id, payload.question)

    history = [
        {"role": m.role, "content": m.content}
        for m in conversation.messages[-16:]
    ]

    result = Orchestrator(db, scope, caller_name=scope.name).run(payload.question, history)

    db.add(Message(
        conversation_id=conversation.id, role="user", content=payload.question,
    ))
    db.add(Message(
        conversation_id=conversation.id,
        role="assistant",
        content=result.answer,
        refused=result.refused,
        category=result.category,
        grounding_suppressed=result.grounding_suppressed,
        tool_calls=[c.as_dict() for c in result.tool_calls],
        latency_ms=result.ms,
    ))
    if not conversation.title:
        conversation.title = payload.question[:120]
    db.commit()

    return AskOut(conversation_id=conversation.id, **result.as_dict())


@router.post("/agent/confirm/", response_model=ConfirmOut,
             dependencies=[Depends(agent_limit)])
def confirm(payload: ConfirmIn, db: DbSession, user: CurrentUser,
            scope: CurrentScope) -> ConfirmOut:
    """Carry out a write the agent proposed and a person agreed to.

    The model gets no second turn here. The token names the tool and the exact
    arguments it was signed with, and the handler is called directly with this
    session's scope -- so the thing that happens is the thing that was shown,
    and the authorization is re-derived rather than carried in the token.

    Re-checking ``roles`` matters even though the proposal was only made to a
    scope that had the tool: a token lives five minutes, and an account can
    stop being a doctor inside five minutes.
    """
    try:
        name, arguments = redeem(payload.token, user.id)
    except ConfirmationError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))

    tool = REGISTRY.get(name)
    if tool is None or scope.role not in tool.roles:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "that confirmation is no longer valid")

    try:
        result = tool.handler(db, scope, **arguments)
    except ToolError as exc:
        # A refusal from the handler is the honest outcome, not a server
        # error: the slot was taken, the visit already has a diagnosis.
        answer, ok, result = str(exc), False, None
    except TypeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "that confirmation is no longer valid")
    else:
        answer, ok = report(name, result), True

    conversation = _conversation(db, user, payload.conversation_id, answer)
    db.add(Message(
        conversation_id=conversation.id, role="assistant", content=answer,
        tool_calls=[{"name": name, "arguments": arguments, "ok": ok, "confirmed": True}],
    ))
    db.commit()

    return ConfirmOut(conversation_id=conversation.id, answer=answer,
                      tool=name, result=result, ok=ok)


def _conversation(db, user, conversation_id: int | None, question: str) -> Conversation:
    if conversation_id:
        existing = db.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user.id
            )
        )
        if existing is not None:
            return existing
    fresh = Conversation(user_id=user.id, title=question[:120])
    db.add(fresh)
    db.commit()
    db.refresh(fresh)
    return fresh


@router.get("/conversations/", response_model=Page)
def list_conversations(db: DbSession, user: CurrentUser) -> Page:
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Conversation.updated_at.desc()).limit(50)).unique().all()
    return Page(count=count, results=[
        ConversationOut(
            id=c.id, title=c.title, created_at=c.created_at,
            updated_at=c.updated_at, message_count=len(c.messages),
        ).model_dump() for c in rows
    ])


@router.get("/conversations/{conversation_id}/", response_model=ConversationDetailOut)
def get_conversation(conversation_id: int, db: DbSession, user: CurrentUser):
    # Ownership is the filter, so there is no separate permission check to
    # forget.
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user.id
        )
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such conversation.")
    return ConversationDetailOut(
        id=conversation.id, title=conversation.title,
        created_at=conversation.created_at, updated_at=conversation.updated_at,
        message_count=len(conversation.messages),
        messages=[MessageOut.model_validate(m) for m in conversation.messages],
    )


@router.delete("/conversations/{conversation_id}/", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: int, db: DbSession, user: CurrentUser) -> None:
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user.id
        )
    )
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such conversation.")
    db.delete(conversation)
    db.commit()


@router.get("/agent/tools/", response_model=ToolListOut)
def list_tools(scope: CurrentScope) -> ToolListOut:
    """What this account's agent can actually do.

    Exposed so the interface shows the real capability list, rather than one
    written by hand in the frontend that drifts from the backend.
    """
    return ToolListOut(
        role=scope.role,
        scope=scope.describe(),
        tools=[
            ToolInfo(name=t.name, description=t.description, writes=t.writes)
            for t in tools_for(scope)
        ],
        tools_total=len(REGISTRY),
    )
