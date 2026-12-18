from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Text, cast, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.conversations.enums import MessageRole
from app.ai.conversations.models import (
    AIConversation,
    AIConversationMessage,
)
from app.ai.conversations.schemas import (
    AssistantMessageMetadata,
    ConversationMessage,
    ConversationRename,
    ConversationSummary,
    PreparedConversationTurn,
)
from app.ai.conversations.store import ConversationHistory
from app.ai.exceptions import AIConversationConflictError
from app.ai.schemas import EngineeringAIResponse, EngineeringQuestion
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    NotFoundError,
    UnauthorizedError,
)
from app.modules.audit.service import record
from app.modules.auth.service import AuthService, eligible
from app.modules.auth.session_binding import SessionBoundPrincipal
from app.modules.permissions.policy import Principal
from app.modules.projects.service import ProjectService
from app.modules.users.models import User
from app.shared.constants import (
    AI_CONVERSATION_DEFAULT_TITLE,
    AI_CONVERSATION_DELETE_AUDIT_ACTION,
    AI_CONVERSATION_MAX_QUESTIONS,
    AI_CONVERSATION_MAX_TURNS,
    AI_CONVERSATION_PAGE_SIZE,
    AI_CONVERSATION_PURGE_BATCH_SIZE,
    AI_CONVERSATION_RENAME_AUDIT_ACTION,
    AI_CONVERSATION_RETENTION_DAYS,
    AI_CONVERSATION_SEARCH_MAX_LENGTH,
    PAGE_SIZE,
)


class PostgresConversationStore:
    """Manage persistent, authorised engineering conversations."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    @staticmethod
    def _retention_cutoff() -> datetime:
        return datetime.now(UTC) - timedelta(
            days=AI_CONVERSATION_RETENTION_DAYS,
        )

    @staticmethod
    def _validate_page(
        offset: int,
        limit: int,
    ) -> None:
        if offset < 0 or not 1 <= limit <= PAGE_SIZE:
            raise BadRequestError("Invalid pagination parameters.")

    @staticmethod
    async def _fresh_principal(
        session: AsyncSession,
        actor: Principal,
    ) -> Principal:
        """Reload session validity, account eligibility and permissions."""

        if isinstance(actor, SessionBoundPrincipal):
            return await AuthService(
                session,
            ).revalidate_bound_principal(
                actor,
            )

        # Trusted internal callers may supply an ordinary
        # principal without an HTTP authentication session.
        user = await session.get(
            User,
            actor.user_id,
        )

        if user is None:
            raise UnauthorizedError()

        return await eligible(
            session,
            user,
        )

    async def _authorize_project(
        self,
        session: AsyncSession,
        actor: Principal,
        project_id: UUID,
    ) -> tuple[Principal, UUID]:
        """Verify current engineering project permissions."""

        principal = await self._fresh_principal(
            session,
            actor,
        )

        project = await ProjectService(session).get(
            principal,
            project_id,
            "report:read",
        )

        principal.require(
            "task:read",
            team_id=project.team_id,
        )

        return principal, project.team_id

    async def _require_conversation(
        self,
        session: AsyncSession,
        principal: Principal,
        team_id: UUID,
        project_id: UUID,
        conversation_id: UUID,
        *,
        write: bool = False,
    ) -> AIConversation:
        """Load an owned, unexpired, authorised conversation."""

        statement = (
            select(AIConversation)
            .where(
                AIConversation.id == conversation_id,
                AIConversation.owner_id == principal.user_id,
                AIConversation.project_id == project_id,
                AIConversation.updated_at > self._retention_cutoff(),
            )
            .with_for_update(read=not write)
        )

        conversation = await session.scalar(statement)

        if conversation is None:
            raise NotFoundError()

        if conversation.requires_github_access:
            principal.require(
                "github:read",
                team_id=team_id,
            )

        return conversation

    @staticmethod
    def _conversation_summary(
        conversation: AIConversation,
    ) -> ConversationSummary:
        return ConversationSummary(
            id=conversation.id,
            project_id=conversation.project_id,
            title=conversation.title,
            revision=conversation.revision,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )

    @staticmethod
    def _message_response(
        message: AIConversationMessage,
    ) -> ConversationMessage:
        response = None

        if message.structured_response is not None:
            response = EngineeringAIResponse.model_validate(message.structured_response)

        return ConversationMessage(
            id=message.id,
            conversation_id=message.conversation_id,
            role=MessageRole(message.role),
            content=message.content,
            sequence_number=message.sequence_number,
            structured_response=response,
            model_name=message.model_name,
            prompt_version=message.prompt_version,
            input_tokens=message.input_tokens,
            output_tokens=message.output_tokens,
            created_at=message.created_at,
        )

    async def prepare_turn(
        self,
        actor: Principal,
        project_id: UUID,
        conversation_id: UUID | None = None,
    ) -> PreparedConversationTurn:
        """Prepare authorised conversational memory."""

        async with self._session_factory() as session:
            principal, team_id = await self._authorize_project(
                session,
                actor,
                project_id,
            )

            github_access = principal.allows(
                "github:read",
                team_id=team_id,
            )

            if conversation_id is None:
                history = ConversationHistory(
                    conversation_id=uuid4(),
                    owner_id=principal.user_id,
                    project_id=project_id,
                    questions=(),
                    revision=0,
                )

                return PreparedConversationTurn(
                    history=history,
                    principal=principal,
                    requires_github_access=github_access,
                )

            conversation = await self._require_conversation(
                session,
                principal,
                team_id,
                project_id,
                conversation_id,
            )

            if conversation.revision >= AI_CONVERSATION_MAX_TURNS:
                raise ConflictError(
                    "Conversation limit reached. Start a new conversation."
                )

            statement = (
                select(AIConversationMessage.content)
                .where(
                    AIConversationMessage.conversation_id == conversation.id,
                    AIConversationMessage.role == MessageRole.USER.value,
                )
                .order_by(AIConversationMessage.sequence_number.desc())
                .limit(AI_CONVERSATION_MAX_QUESTIONS)
            )

            questions = (await session.scalars(statement)).all()

            history = ConversationHistory(
                conversation_id=conversation.id,
                owner_id=conversation.owner_id,
                project_id=conversation.project_id,
                questions=tuple(reversed(questions)),
                revision=conversation.revision,
            )

            return PreparedConversationTurn(
                history=history,
                principal=principal,
                requires_github_access=(
                    conversation.requires_github_access or github_access
                ),
            )

    async def append_turn(
        self,
        actor: Principal,
        prepared: PreparedConversationTurn,
        question: EngineeringQuestion,
        response: EngineeringAIResponse,
        metadata: AssistantMessageMetadata,
    ) -> ConversationHistory:
        """Atomically persist a successful user and assistant turn."""

        history = prepared.history

        if (
            history.owner_id != actor.user_id
            or prepared.principal.user_id != actor.user_id
        ):
            raise NotFoundError()

        # A prepared turn must remain bound to the
        # authentication credential that initiated it.
        requires_session_binding = isinstance(
            actor, SessionBoundPrincipal
        ) or isinstance(
            prepared.principal,
            SessionBoundPrincipal,
        )

        if requires_session_binding and (
            not isinstance(actor, SessionBoundPrincipal)
            or not actor.matches_session(
                prepared.principal,
            )
        ):
            raise UnauthorizedError(
                "Invalid or expired credentials.",
            )

        if not 0 <= history.revision < AI_CONVERSATION_MAX_TURNS:
            raise ConflictError("Invalid conversation revision or turn limit reached.")

        # Revalidate server-generated data before persistence.
        question = EngineeringQuestion.model_validate(question.model_dump())

        response = EngineeringAIResponse.model_validate(response.model_dump())

        metadata = AssistantMessageMetadata.model_validate(metadata.model_dump())

        next_revision = history.revision + 1

        async with self._session_factory.begin() as session:
            principal, team_id = await self._authorize_project(
                session,
                actor,
                history.project_id,
            )

            if prepared.requires_github_access:
                principal.require(
                    "github:read",
                    team_id=team_id,
                )

            if history.revision == 0:
                insert_statement = (
                    insert(AIConversation)
                    .values(
                        id=history.conversation_id,
                        owner_id=principal.user_id,
                        project_id=history.project_id,
                        title=AI_CONVERSATION_DEFAULT_TITLE,
                        revision=next_revision,
                        requires_github_access=(prepared.requires_github_access),
                    )
                    .on_conflict_do_nothing(
                        index_elements=[AIConversation.id],
                    )
                    .returning(AIConversation.id)
                )

                saved_id = await session.scalar(insert_statement)

                if saved_id is None:
                    raise AIConversationConflictError()

            else:
                conversation = await self._require_conversation(
                    session,
                    principal,
                    team_id,
                    history.project_id,
                    history.conversation_id,
                    write=True,
                )

                if conversation.revision != history.revision:
                    raise AIConversationConflictError()

                update_statement = (
                    update(AIConversation)
                    .where(
                        AIConversation.id == history.conversation_id,
                        AIConversation.revision == history.revision,
                    )
                    .values(
                        revision=next_revision,
                        updated_at=datetime.now(UTC),
                        requires_github_access=(
                            conversation.requires_github_access
                            or prepared.requires_github_access
                        ),
                    )
                    .returning(AIConversation.id)
                )

                saved_id = await session.scalar(update_statement)

                if saved_id is None:
                    raise AIConversationConflictError()

            user_message = AIConversationMessage(
                conversation_id=history.conversation_id,
                role=MessageRole.USER.value,
                content=question.question,
                sequence_number=next_revision * 2 - 1,
            )

            assistant_message = AIConversationMessage(
                conversation_id=history.conversation_id,
                role=MessageRole.ASSISTANT.value,
                content=response.summary,
                structured_response=response.model_dump(mode="json"),
                sequence_number=next_revision * 2,
                model_name=metadata.model_name,
                prompt_version=metadata.prompt_version,
                input_tokens=metadata.input_tokens,
                output_tokens=metadata.output_tokens,
            )

            session.add_all([user_message, assistant_message])

            await session.flush()

        questions = (
            *history.questions,
            question.question,
        )[-AI_CONVERSATION_MAX_QUESTIONS:]

        return replace(
            history,
            questions=questions,
            revision=next_revision,
        )

    async def list_conversations(
        self,
        actor: Principal,
        project_id: UUID,
        *,
        offset: int = 0,
        limit: int = AI_CONVERSATION_PAGE_SIZE,
    ) -> list[ConversationSummary]:
        """Return only currently authorised conversations."""

        self._validate_page(offset, limit)

        async with self._session_factory() as session:
            principal, team_id = await self._authorize_project(
                session,
                actor,
                project_id,
            )

            statement = select(AIConversation).where(
                AIConversation.owner_id == principal.user_id,
                AIConversation.project_id == project_id,
                AIConversation.updated_at > self._retention_cutoff(),
            )

            if not principal.allows(
                "github:read",
                team_id=team_id,
            ):
                statement = statement.where(
                    AIConversation.requires_github_access.is_(False)
                )

            statement = (
                statement.order_by(
                    AIConversation.updated_at.desc(),
                    AIConversation.id,
                )
                .offset(offset)
                .limit(limit)
            )

            records = (await session.scalars(statement)).all()

            return [self._conversation_summary(record) for record in records]

    async def get_conversation(
        self,
        actor: Principal,
        project_id: UUID,
        conversation_id: UUID,
    ) -> ConversationSummary:
        """Retrieve authorised conversation metadata."""

        async with self._session_factory() as session:
            principal, team_id = await self._authorize_project(
                session,
                actor,
                project_id,
            )

            conversation = await self._require_conversation(
                session,
                principal,
                team_id,
                project_id,
                conversation_id,
            )

            return self._conversation_summary(conversation)

    async def list_messages(
        self,
        actor: Principal,
        project_id: UUID,
        conversation_id: UUID,
        *,
        after_sequence: int = 0,
        limit: int = AI_CONVERSATION_PAGE_SIZE,
    ) -> list[ConversationMessage]:
        """Retrieve a bounded page of authorised messages."""

        self._validate_page(after_sequence, limit)

        async with self._session_factory() as session:
            principal, team_id = await self._authorize_project(
                session,
                actor,
                project_id,
            )

            conversation = await self._require_conversation(
                session,
                principal,
                team_id,
                project_id,
                conversation_id,
            )

            statement = (
                select(AIConversationMessage)
                .where(
                    AIConversationMessage.conversation_id == conversation.id,
                    AIConversationMessage.sequence_number > after_sequence,
                )
                .order_by(AIConversationMessage.sequence_number)
                .limit(limit)
            )

            messages = (await session.scalars(statement)).all()

            return [self._message_response(message) for message in messages]

    async def search_messages(
        self,
        actor: Principal,
        project_id: UUID,
        conversation_id: UUID,
        query: str,
        *,
        after_sequence: int = 0,
        limit: int = AI_CONVERSATION_PAGE_SIZE,
    ) -> list[ConversationMessage]:
        """Search message content inside one authorised conversation."""

        self._validate_page(after_sequence, limit)

        query = query.strip()

        if not 1 <= len(query) <= AI_CONVERSATION_SEARCH_MAX_LENGTH:
            raise BadRequestError("Invalid conversation search query.")

        async with self._session_factory() as session:
            principal, team_id = await self._authorize_project(
                session,
                actor,
                project_id,
            )

            conversation = await self._require_conversation(
                session,
                principal,
                team_id,
                project_id,
                conversation_id,
            )

            statement = (
                select(AIConversationMessage)
                .where(
                    AIConversationMessage.conversation_id == conversation.id,
                    AIConversationMessage.sequence_number > after_sequence,
                    or_(
                        AIConversationMessage.content.icontains(
                            query,
                            autoescape=True,
                        ),
                        cast(
                            AIConversationMessage.structured_response,
                            Text,
                        ).icontains(
                            query,
                            autoescape=True,
                        ),
                    ),
                )
                .order_by(AIConversationMessage.sequence_number)
                .limit(limit)
            )

            messages = (await session.scalars(statement)).all()

            return [self._message_response(message) for message in messages]

    async def rename_conversation(
        self,
        actor: Principal,
        project_id: UUID,
        conversation_id: UUID,
        payload: ConversationRename,
    ) -> None:
        """Rename and audit an owned, authorised conversation."""

        payload = ConversationRename.model_validate(
            payload.model_dump(),
        )

        async with self._session_factory.begin() as session:
            principal, team_id = await self._authorize_project(
                session,
                actor,
                project_id,
            )

            conversation = await self._require_conversation(
                session,
                principal,
                team_id,
                project_id,
                conversation_id,
                write=True,
            )

            await session.execute(
                update(AIConversation)
                .where(
                    AIConversation.id == conversation.id,
                )
                .values(
                    title=payload.title,
                    updated_at=AIConversation.updated_at,
                )
            )

            await record(
                session=session,
                actor=principal.user_id,
                action=AI_CONVERSATION_RENAME_AUDIT_ACTION,
                resource_id=conversation.id,
            )

    async def delete_conversation(
        self,
        actor: Principal,
        project_id: UUID,
        conversation_id: UUID,
    ) -> None:
        """Delete and audit a conversation owned by an active user."""

        async with self._session_factory.begin() as session:
            principal = await self._fresh_principal(
                session,
                actor,
            )

            statement = (
                delete(AIConversation)
                .where(
                    AIConversation.id == conversation_id,
                    AIConversation.owner_id == principal.user_id,
                    AIConversation.project_id == project_id,
                )
                .returning(AIConversation.id)
            )

            deleted_id = await session.scalar(statement)

            if deleted_id is None:
                raise NotFoundError()

            await record(
                session=session,
                actor=principal.user_id,
                action=AI_CONVERSATION_DELETE_AUDIT_ACTION,
                resource_id=deleted_id,
            )

    async def purge_expired(self) -> int:
        """Remove a bounded batch of expired conversations."""

        async with self._session_factory.begin() as session:
            candidates = (
                select(AIConversation.id)
                .where(AIConversation.updated_at <= self._retention_cutoff())
                .order_by(
                    AIConversation.updated_at,
                    AIConversation.id,
                )
                .limit(AI_CONVERSATION_PURGE_BATCH_SIZE)
                .with_for_update(skip_locked=True)
            )

            statement = (
                delete(AIConversation)
                .where(AIConversation.id.in_(candidates))
                .returning(AIConversation.id)
            )

            removed = await session.scalars(statement)

            return len(removed.all())
