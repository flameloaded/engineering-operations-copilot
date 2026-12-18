from uuid import UUID

from fastapi import APIRouter, Response, status

from app.ai.conversations.api_params import (
    ConversationLimit,
    ConversationOffset,
    MessageCursor,
)
from app.ai.conversations.dependencies import (
    ConversationStoreDependency,
    CopilotServiceDependency,
    GenerationLimiterDependency,
)
from app.ai.conversations.schemas import (
    ConversationMessage,
    ConversationMessagePage,
    ConversationPage,
    ConversationRename,
    ConversationSearchRequest,
    ConversationSummary,
)
from app.ai.schemas import (
    EngineeringConversationResponse,
    EngineeringQuestion,
)
from app.modules.auth.dependencies import GenerationPrincipal
from app.schemas.responses import SuccessResponse
from app.shared.constants import (
    AI_CONVERSATION_MAX_MESSAGES,
    AI_CONVERSATION_MAX_OFFSET,
    AI_CONVERSATION_PAGE_SIZE,
    HTTP_CACHE_CONTROL_HEADER,
    HTTP_CACHE_CONTROL_NO_STORE,
)

router = APIRouter(
    prefix="/projects/{project_id}/ai/conversations",
    tags=["AI Conversations"],
)


def _prevent_caching(response: Response) -> None:
    """Prevent compliant caches from storing conversation responses."""

    response.headers[HTTP_CACHE_CONTROL_HEADER] = HTTP_CACHE_CONTROL_NO_STORE


def _build_message_page(
    messages: list[ConversationMessage],
    after_sequence: int,
    limit: int,
) -> ConversationMessagePage:
    """Create sequence-based pagination metadata."""

    next_after_sequence: int | None = None

    if messages and len(messages) == limit:
        last_sequence = messages[-1].sequence_number

        if last_sequence < AI_CONVERSATION_MAX_MESSAGES:
            next_after_sequence = last_sequence

    return ConversationMessagePage(
        items=messages,
        after_sequence=after_sequence,
        limit=limit,
        next_after_sequence=next_after_sequence,
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
)
async def start_conversation(
    project_id: UUID,
    question: EngineeringQuestion,
    response: Response,
    principal: GenerationPrincipal,
    limiter: GenerationLimiterDependency,
    store: ConversationStoreDependency,
    service: CopilotServiceDependency,
) -> SuccessResponse[EngineeringConversationResponse]:
    """Start an authorised persistent AI conversation."""

    async with limiter.acquire(principal.user_id):
        result = await service.analyze_conversation(
            actor=principal,
            project_id=project_id,
            question=question,
            store=store,
            conversation_id=None,
        )

    _prevent_caching(response)

    return SuccessResponse[EngineeringConversationResponse].create(
        result,
        message="Conversation created successfully.",
    )


@router.post(
    "/{conversation_id}/messages",
    status_code=status.HTTP_201_CREATED,
)
async def continue_conversation(
    project_id: UUID,
    conversation_id: UUID,
    question: EngineeringQuestion,
    response: Response,
    principal: GenerationPrincipal,
    limiter: GenerationLimiterDependency,
    store: ConversationStoreDependency,
    service: CopilotServiceDependency,
) -> SuccessResponse[EngineeringConversationResponse]:
    """Add a new authorised turn to a persistent conversation."""

    async with limiter.acquire(principal.user_id):
        result = await service.analyze_conversation(
            actor=principal,
            project_id=project_id,
            question=question,
            store=store,
            conversation_id=conversation_id,
        )

    _prevent_caching(response)

    return SuccessResponse[EngineeringConversationResponse].create(
        result,
        message="Conversation updated successfully.",
    )


@router.get("")
async def list_conversations(
    project_id: UUID,
    response: Response,
    principal: GenerationPrincipal,
    store: ConversationStoreDependency,
    offset: ConversationOffset = 0,
    limit: ConversationLimit = AI_CONVERSATION_PAGE_SIZE,
) -> SuccessResponse[ConversationPage]:
    """Retrieve a page of currently authorised conversations."""

    conversations = await store.list_conversations(
        actor=principal,
        project_id=project_id,
        offset=offset,
        limit=limit,
    )

    next_offset: int | None = None
    candidate_offset = offset + len(conversations)

    if len(conversations) == limit and candidate_offset <= AI_CONVERSATION_MAX_OFFSET:
        next_offset = candidate_offset

    page = ConversationPage(
        items=conversations,
        offset=offset,
        limit=limit,
        next_offset=next_offset,
    )

    _prevent_caching(response)

    return SuccessResponse[ConversationPage].create(
        page,
        message="Conversations retrieved successfully.",
    )


@router.get("/{conversation_id}")
async def get_conversation(
    project_id: UUID,
    conversation_id: UUID,
    response: Response,
    principal: GenerationPrincipal,
    store: ConversationStoreDependency,
) -> SuccessResponse[ConversationSummary]:
    """Retrieve metadata for one authorised conversation."""

    conversation = await store.get_conversation(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
    )

    _prevent_caching(response)

    return SuccessResponse[ConversationSummary].create(
        conversation,
        message="Conversation retrieved successfully.",
    )


@router.get("/{conversation_id}/messages")
async def list_messages(
    project_id: UUID,
    conversation_id: UUID,
    response: Response,
    principal: GenerationPrincipal,
    store: ConversationStoreDependency,
    after_sequence: MessageCursor = 0,
    limit: ConversationLimit = AI_CONVERSATION_PAGE_SIZE,
) -> SuccessResponse[ConversationMessagePage]:
    """Retrieve a page of authorised transcript messages."""

    messages = await store.list_messages(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
        after_sequence=after_sequence,
        limit=limit,
    )

    page = _build_message_page(
        messages,
        after_sequence,
        limit,
    )

    _prevent_caching(response)

    return SuccessResponse[ConversationMessagePage].create(
        page,
        message="Conversation messages retrieved successfully.",
    )


@router.post("/{conversation_id}/messages/search")
async def search_messages(
    project_id: UUID,
    conversation_id: UUID,
    payload: ConversationSearchRequest,
    response: Response,
    principal: GenerationPrincipal,
    store: ConversationStoreDependency,
    after_sequence: MessageCursor = 0,
    limit: ConversationLimit = AI_CONVERSATION_PAGE_SIZE,
) -> SuccessResponse[ConversationMessagePage]:
    """Search historical messages in an authorised conversation."""

    messages = await store.search_messages(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
        query=payload.query,
        after_sequence=after_sequence,
        limit=limit,
    )

    page = _build_message_page(
        messages,
        after_sequence,
        limit,
    )

    _prevent_caching(response)

    return SuccessResponse[ConversationMessagePage].create(
        page,
        message="Conversation search completed successfully.",
    )


@router.patch(
    "/{conversation_id}",
    status_code=status.HTTP_200_OK,
)
async def rename_conversation(
    project_id: UUID,
    conversation_id: UUID,
    payload: ConversationRename,
    response: Response,
    principal: GenerationPrincipal,
    store: ConversationStoreDependency,
) -> SuccessResponse[None]:
    """Rename an owned and authorised AI conversation."""

    await store.rename_conversation(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
        payload=payload,
    )

    _prevent_caching(response)

    return SuccessResponse[None].create(
        None,
        message="Conversation renamed successfully.",
    )


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_conversation(
    project_id: UUID,
    conversation_id: UUID,
    principal: GenerationPrincipal,
    store: ConversationStoreDependency,
) -> Response:
    """Delete a conversation owned by the authenticated user."""

    await store.delete_conversation(
        actor=principal,
        project_id=project_id,
        conversation_id=conversation_id,
    )

    response = Response(
        status_code=status.HTTP_204_NO_CONTENT,
    )

    _prevent_caching(response)

    return response
