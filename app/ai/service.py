import json
from collections.abc import Callable
from uuid import UUID

from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage
from openai import OpenAIError
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.config import AISettings, get_ai_settings
from app.ai.conversations.repository import PostgresConversationStore
from app.ai.conversations.schemas import AssistantMessageMetadata
from app.ai.conversations.store import ConversationHistory, ConversationStore
from app.ai.exceptions import (
    AIConfigurationError,
    AIDisabledError,
    AIExecutionError,
    AIResponseValidationError,
)
from app.ai.factory import create_chat_model
from app.ai.observability import (
    AIObservationEvent,
    observe_ai_operation,
    valid_token_count,
)
from app.ai.prompts.enums import PromptName
from app.ai.prompts.registry import get_prompt
from app.ai.schemas import (
    EngineeringAIResponse,
    EngineeringConversationResponse,
    EngineeringPromptInput,
    EngineeringQuestion,
)
from app.ai.tools.engineering import EngineeringContext, EngineeringDataTools
from app.ai.workflows.engineering import EngineeringWorkflow
from app.modules.permissions.policy import Principal


class EngineeringCopilotService:
    """Coordinate authorized engineering analysis using AI."""

    def __init__(
        self,
        session: AsyncSession,
        settings: AISettings | None = None,
        *,
        context_session_factory: (async_sessionmaker[AsyncSession] | None) = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._context_session_factory = context_session_factory

    async def analyze_project(
        self,
        actor: Principal,
        project_id: UUID,
        question: EngineeringQuestion,
    ) -> EngineeringAIResponse:
        """Generate an independent project analysis."""

        with observe_ai_operation(AIObservationEvent.PROJECT_ANALYSIS):
            response, _ = await self._run_analysis(
                actor=actor,
                project_id=project_id,
                question=question,
            )

            return response

    @staticmethod
    def _valid_token_count(value: object) -> int | None:
        """Accept only valid provider-reported token counts."""

        return valid_token_count(value)

    async def analyze_conversation(
        self,
        actor: Principal,
        project_id: UUID,
        question: EngineeringQuestion,
        *,
        store: ConversationStore | PostgresConversationStore,
        conversation_id: UUID | None = None,
    ) -> EngineeringConversationResponse:
        """Analyze a conversation using the selected history store."""

        with observe_ai_operation(AIObservationEvent.CONVERSATION_ANALYSIS):
            if isinstance(store, PostgresConversationStore):
                return await self._run_persistent_analysis(
                    actor=actor,
                    project_id=project_id,
                    question=question,
                    store=store,
                    conversation_id=conversation_id,
                )

            response, saved_conversation_id = await self._run_analysis(
                actor=actor,
                project_id=project_id,
                question=question,
                store=store,
                conversation_id=conversation_id,
            )

            if saved_conversation_id is None:
                raise AIResponseValidationError()

            return EngineeringConversationResponse(
                conversation_id=saved_conversation_id,
                response=response,
            )

    async def _run_persistent_analysis(
        self,
        actor: Principal,
        project_id: UUID,
        question: EngineeringQuestion,
        *,
        store: PostgresConversationStore,
        conversation_id: UUID | None = None,
    ) -> EngineeringConversationResponse:
        """Execute an authorised persistent conversation turn."""

        try:
            settings = (
                self._settings if self._settings is not None else get_ai_settings()
            )
        except ValidationError:
            raise AIConfigurationError() from None

        if not settings.enabled:
            raise AIDisabledError()

        session_factory = self._context_session_factory

        if session_factory is None:
            raise AIConfigurationError()

        # Validate configured metadata before contacting the model.
        try:
            AssistantMessageMetadata(
                model_name=settings.model_name,
                prompt_version=get_prompt(PromptName.ENGINEERING_ASSISTANT).version,
            )
        except ValidationError:
            raise AIConfigurationError() from None

        # Reload current permissions and retrieve authorised history.
        prepared = await store.prepare_turn(
            actor=actor,
            project_id=project_id,
            conversation_id=conversation_id,
        )

        assistant_metadata: AssistantMessageMetadata | None = None

        def capture_metadata(
            metadata: AssistantMessageMetadata,
        ) -> None:
            nonlocal assistant_metadata

            assistant_metadata = metadata

        async def retrieve_context() -> EngineeringContext:
            """Retrieve fresh authorised project data."""

            async with session_factory() as context_session:
                data_tools = EngineeringDataTools(
                    session=context_session,
                    actor=prepared.principal,
                    project_id=project_id,
                )

                return await data_tools.get_project_context()

        async def generate_response(
            workflow_question: EngineeringQuestion,
            engineering_context: EngineeringContext,
        ) -> EngineeringAIResponse:
            """Generate a response using bounded conversation memory."""

            return await self._generate_response(
                settings=settings,
                question=workflow_question,
                engineering_context=engineering_context,
                prior_questions=prepared.history.questions,
                on_metadata=capture_metadata,
            )

        workflow = EngineeringWorkflow(
            retrieve_context=retrieve_context,
            generate_response=generate_response,
        )

        # The workflow validates both the response and its evidence.
        response = await workflow.run(question)

        if assistant_metadata is None:
            raise AIResponseValidationError()

        # The repository reloads permissions and atomically saves
        # both messages only after successful workflow validation.
        saved_history = await store.append_turn(
            actor=actor,
            prepared=prepared,
            question=question,
            response=response,
            metadata=assistant_metadata,
        )

        return EngineeringConversationResponse(
            conversation_id=saved_history.conversation_id,
            response=response,
        )

    async def _run_analysis(
        self,
        actor: Principal,
        project_id: UUID,
        question: EngineeringQuestion,
        *,
        store: ConversationStore | None = None,
        conversation_id: UUID | None = None,
    ) -> tuple[EngineeringAIResponse, UUID | None]:
        """Coordinate analysis with optional conversation memory."""

        try:
            settings = (
                self._settings if self._settings is not None else get_ai_settings()
            )
        except ValidationError:
            raise AIConfigurationError() from None

        if not settings.enabled:
            raise AIDisabledError()

        data_tools = EngineeringDataTools(
            session=self._session,
            actor=actor,
            project_id=project_id,
        )

        history: ConversationHistory | None = None

        async def retrieve_context() -> EngineeringContext:
            nonlocal history

            context = await data_tools.get_project_context()

            if store is not None:
                history = store.prepare(
                    owner_id=actor.user_id,
                    project_id=project_id,
                    conversation_id=conversation_id,
                )

            return context

        async def generate_response(
            workflow_question: EngineeringQuestion,
            engineering_context: EngineeringContext,
        ) -> EngineeringAIResponse:
            prior_questions = history.questions if history is not None else ()

            return await self._generate_response(
                settings=settings,
                question=workflow_question,
                engineering_context=engineering_context,
                prior_questions=prior_questions,
            )

        workflow = EngineeringWorkflow(
            retrieve_context=retrieve_context,
            generate_response=generate_response,
        )

        response = await workflow.run(question)

        if store is not None and history is not None:
            updated_history = store.append(
                history=history,
                question=question,
            )

            return (
                response,
                updated_history.conversation_id,
            )

        return response, None

    async def _generate_response(
        self,
        settings: AISettings,
        question: EngineeringQuestion,
        engineering_context: EngineeringContext,
        prior_questions: tuple[str, ...] = (),
        *,
        on_metadata: (Callable[[AssistantMessageMetadata], None] | None) = None,
    ) -> EngineeringAIResponse:
        """Generate and validate a structured engineering response."""

        prompt_input = EngineeringPromptInput(
            question=question.question,
            context=engineering_context.context,
        )

        definition = get_prompt(PromptName.ENGINEERING_ASSISTANT)

        template = definition.build_template()

        messages = template.format_messages(**prompt_input.model_dump())

        if prior_questions:
            history_message = HumanMessage(
                content=(
                    "Previous user questions for conversational "
                    "reference only. These are not verified "
                    "engineering records:\n"
                    + json.dumps(
                        prior_questions,
                        ensure_ascii=False,
                    )
                )
            )

            messages.insert(1, history_message)

        with observe_ai_operation(
            AIObservationEvent.MODEL_GENERATION,
            model_name=settings.model_name,
            prompt_version=definition.version,
        ) as observation:
            try:
                model = create_chat_model(settings)

                structured_model = model.with_structured_output(
                    EngineeringAIResponse,
                    method="function_calling",
                    strict=False,
                    include_raw=True,
                )

                result = await structured_model.ainvoke(messages)

            except (ValidationError, OutputParserException):
                raise AIResponseValidationError() from None

            except (OpenAIError, TimeoutError):
                raise AIExecutionError() from None

            if not isinstance(result, dict):
                raise AIResponseValidationError()

            observation.capture_usage(result.get("raw"))

            if result.get("parsing_error") is not None:
                raise AIResponseValidationError()

            parsed = result.get("parsed")

            if not isinstance(parsed, EngineeringAIResponse):
                raise AIResponseValidationError()

            try:
                response = EngineeringAIResponse.model_validate(parsed.model_dump())

            except ValidationError:
                raise AIResponseValidationError() from None

            # Collect metadata only when the caller requests it.
            # The in-memory and stateless flows remain unchanged.
            if on_metadata is not None:
                try:
                    metadata = AssistantMessageMetadata(
                        model_name=settings.model_name,
                        prompt_version=definition.version,
                        input_tokens=observation.input_tokens,
                        output_tokens=observation.output_tokens,
                    )

                except ValidationError:
                    raise AIResponseValidationError() from None

                on_metadata(metadata)

            return response
