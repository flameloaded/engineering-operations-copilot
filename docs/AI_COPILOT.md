# Core AI Engineering Operations Copilot

## Overview

The Core AI Copilot provides authorized, conversational
engineering intelligence using structured project information.

The implementation combines FastAPI, LangChain, LangGraph,
SQLAlchemy and PostgreSQL.

The application operates within a single-company engineering
platform and does not use multi-tenancy.

## Implemented capabilities

- Configurable AI provider and model settings.
- Versioned engineering prompt templates.
- Structured AI response validation.
- Authorized engineering context retrieval.
- Evidence identifier validation.
- LangGraph workflow orchestration.
- Persistent AI conversations and message history.
- Conversation pagination, search, rename and deletion.
- Conversation ownership and project-level authorization.
- Authentication session revalidation before persistence.
- PostgreSQL-backed distributed generation rate limiting.
- AI conversation retention and cleanup.
- Structured AI observability and token metadata.
- Administrator AI usage reporting.

## AI request workflow

1. Authenticate the requesting user.
2. Verify project permissions and conversation ownership.
3. Reserve AI generation capacity.
4. Retrieve authorized engineering context.
5. Build the versioned engineering prompt.
6. Generate a structured AI response.
7. Validate the response and evidence identifiers.
8. Revalidate permissions and authentication credentials.
9. Atomically persist the user and assistant messages.
10. Return the validated response.

## Conversation API

Base path:

/api/v1/projects/{project_id}/ai/conversations

| Method | Relative path | Description |
|---|---|---|
| POST | / | Start a conversation |
| GET | / | List conversations |
| GET | /{conversation_id} | Retrieve conversation metadata |
| POST | /{conversation_id}/messages | Continue conversation |
| GET | /{conversation_id}/messages | Retrieve message history |
| POST | /{conversation_id}/messages/search | Search conversation messages |
| PATCH | /{conversation_id} | Rename conversation |
| DELETE | /{conversation_id} | Delete conversation |

The collection routes use the base path without a trailing slash.

## Administrator usage reporting

GET /api/v1/ai/usage?days=30

Access is restricted to system administrators.

The report provides:

- Saved assistant message counts.
- Known input and output token consumption.
- Combined recorded token consumption.
- Token metadata completeness.
- A bounded UTC reporting window.

Usage reports represent retained, successfully persisted
assistant messages rather than complete provider billing records.

## Database tables

- ai_conversations
- ai_conversation_messages
- ai_generation_states

Database migrations:

- 0004: Persistent conversations and messages.
- 0005: Distributed AI generation state.

## Conversation retention

Conversation retention is based on the configured inactivity
period.

Expired conversation cleanup is available through:

    uv run --locked python -m app.ai.conversations.retention

This command permanently deletes eligible conversations and
their associated messages.

Verify the database target before running it.

Automatic retention scheduling remains future work.

## Security considerations

- User identity is derived from authenticated credentials.
- Conversation ownership and current project permissions
  are enforced by the backend.
- Previous questions and retrieved text are untrusted context.
- Unauthorized evidence identifiers are rejected.
- Failed or unauthorized generation turns are not persisted.
- Rate limiting is coordinated through PostgreSQL.
- Sensitive AI request content is excluded from the defined
  structured observability events.
- Administrators cannot bypass private conversation ownership
  merely through the usage reporting endpoint.

## Known limitations

- Evidence identifier validation does not prove that every
  generated factual claim is correct.
- System prompts cannot guarantee complete resistance to
  prompt injection.
- Automated tests simulate provider responses and do not
  replace live-model quality evaluation.
- Provider billing may include usage not recorded in saved
  assistant messages.
- Dedicated reporting indexes and production load tests
  remain outstanding.
- Automatic retention scheduling is not yet configured.
- Knowledge base retrieval and RAG are planned for Phase 9.

## Quality requirements

- Ruff linting and formatting checks.
- Mypy static type checking.
- Minimum 90% application code coverage.
- PostgreSQL integration testing.
- Alembic migration consistency checks.

Phase completion requires passing the final quality gates
and reviewing the resulting source changes.