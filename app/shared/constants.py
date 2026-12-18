from typing import Final

# User identity constraints
USER_EMAIL_MAX_LENGTH: Final[int] = 254
USER_DISPLAY_NAME_MAX_LENGTH: Final[int] = 150


# Engineering team constraints
TEAM_NAME_MAX_LENGTH: Final[int] = 150
TEAM_SLUG_MAX_LENGTH: Final[int] = 100

TEAM_SLUG_PATTERN: Final[str] = r"^[a-z0-9]+(-[a-z0-9]+)*$"


# Role constraints
ROLE_KEY_MAX_LENGTH: Final[int] = 100
ROLE_NAME_MAX_LENGTH: Final[int] = 150


# Permission constraints
PERMISSION_CODE_MAX_LENGTH: Final[int] = 150


# IAM identifier patterns
IAM_IDENTIFIER_PATTERN: Final[str] = r"[a-z][a-z0-9]*(_[a-z0-9]+)*"

ROLE_KEY_PATTERN: Final[str] = rf"^{IAM_IDENTIFIER_PATTERN}$"

PERMISSION_CODE_PATTERN: Final[str] = (
    rf"^{IAM_IDENTIFIER_PATTERN}:{IAM_IDENTIFIER_PATTERN}:(global|team|assigned|own)$"
)

# Backend API and security limits
API_PREFIX: Final[str] = "/api/v1"
PAGE_SIZE: Final[int] = 100
TITLE_MAX_LENGTH: Final[int] = 200
DESCRIPTION_MAX_LENGTH: Final[int] = 10000
PASSWORD_MIN_LENGTH: Final[int] = 15
PASSWORD_MAX_LENGTH: Final[int] = 128
ACCESS_TOKEN_MINUTES: Final[int] = 15
SESSION_DAYS: Final[int] = 7
ACTION_TOKEN_MINUTES: Final[int] = 30
TOKEN_BYTES: Final[int] = 32
TOKEN_DIGEST_LENGTH: Final[int] = 64
SCRYPT_N: Final[int] = 2**17
SCRYPT_R: Final[int] = 8
SCRYPT_P: Final[int] = 1
SCRYPT_MAX_MEMORY: Final[int] = 256 * 1024 * 1024
GITHUB_API_URL: Final[str] = "https://api.github.com"
GITHUB_API_VERSION: Final[str] = "2022-11-28"
GITHUB_PAGE_SIZE: Final[int] = 100
GITHUB_MAX_PAGES: Final[int] = 10
GITHUB_TIMEOUT_SECONDS: Final[int] = 20
GITHUB_NAME_PATTERN: Final[str] = r"^[A-Za-z0-9_.-]{1,100}$"
SYSTEM_ADMIN_ROLE: Final[str] = "super_admin"


# AI configuration defaults
AI_DEFAULT_MODEL: Final[str] = "gpt-6-luna"
AI_DEFAULT_TIMEOUT_SECONDS: Final[int] = 30
AI_DEFAULT_MAX_OUTPUT_TOKENS: Final[int] = 4096
AI_DEFAULT_MAX_RETRIES: Final[int] = 2


# AI provider identifiers
AI_PROVIDER_OPENAI: Final = "openai"


# AI error codes
AI_DISABLED_ERROR_CODE: Final[str] = "AI_DISABLED"

AI_PROVIDER_UNSUPPORTED_ERROR_CODE: Final[str] = "AI_PROVIDER_UNSUPPORTED"

AI_CONFIGURATION_ERROR_CODE: Final[str] = "AI_CONFIGURATION_ERROR"


# AI prompt versions
AI_ENGINEERING_PROMPT_VERSION: Final[str] = "1.2.0"


# AI input validation limits
AI_QUESTION_MAX_LENGTH: Final[int] = 2_000
AI_CONTEXT_MAX_LENGTH: Final[int] = 50_000


# AI output validation limits
AI_RESPONSE_TEXT_MAX_LENGTH: Final[int] = 2_000
AI_RESPONSE_MAX_ITEMS: Final[int] = 20


# AI evidence validation limits
AI_EVIDENCE_ID_MAX_LENGTH: Final[int] = 128
AI_EVIDENCE_MAX_ITEMS: Final[int] = 10


# AI engineering evidence identifiers
AI_PROJECT_SNAPSHOT_EVIDENCE_PREFIX: Final[str] = "project_snapshot"


# AI execution error codes
AI_EXECUTION_ERROR_CODE: Final[str] = "AI_EXECUTION_ERROR"

AI_INVALID_RESPONSE_ERROR_CODE: Final[str] = "AI_INVALID_RESPONSE"

AI_INVALID_EVIDENCE_ERROR_CODE: Final[str] = "AI_INVALID_EVIDENCE"


# AI conversation memory limits
AI_CONVERSATION_MAX_QUESTIONS: Final[int] = 6
AI_CONVERSATION_MAX_THREADS: Final[int] = 128


# AI conversation error codes
AI_CONVERSATION_CONFLICT_ERROR_CODE: Final[str] = "AI_CONVERSATION_CONFLICT"

AI_CONVERSATION_CAPACITY_ERROR_CODE: Final[str] = "AI_CONVERSATION_CAPACITY"


# AI conversation retention
AI_CONVERSATION_RETENTION_DAYS: Final[int] = 30

# AI persistent conversation limits
AI_CONVERSATION_MAX_TURNS: Final[int] = 500

AI_CONVERSATION_MAX_MESSAGES: Final[int] = AI_CONVERSATION_MAX_TURNS * 2

# AI message metadata limits
AI_MESSAGE_MODEL_NAME_MAX_LENGTH: Final[int] = 128
AI_MESSAGE_PROMPT_VERSION_MAX_LENGTH: Final[int] = 32


# AI conversation retrieval
AI_CONVERSATION_PAGE_SIZE: Final[int] = 20
AI_CONVERSATION_SEARCH_MAX_LENGTH: Final[int] = 200
AI_CONVERSATION_DEFAULT_TITLE: Final[str] = "Engineering conversation"

# AI conversation maintenance
AI_CONVERSATION_PURGE_BATCH_SIZE: Final[int] = 100


AI_TOKEN_COUNT_MAX: Final[int] = 2_147_483_647


# AI generation rate limits
AI_GENERATION_MAX_REQUESTS: Final[int] = 5
AI_GENERATION_WINDOW_SECONDS: Final[int] = 60
AI_GENERATION_MAX_TRACKED_USERS: Final[int] = 4_096
AI_GENERATION_BUSY_RETRY_SECONDS: Final[int] = 5


# AI conversation pagination bounds
AI_CONVERSATION_MAX_OFFSET: Final[int] = 2_147_483_647


# AI conversation audit actions
AI_CONVERSATION_RENAME_AUDIT_ACTION: Final[str] = "ai.conversation.rename"

AI_CONVERSATION_DELETE_AUDIT_ACTION: Final[str] = "ai.conversation.delete"


# HTTP response security headers
HTTP_CACHE_CONTROL_HEADER: Final[str] = "Cache-Control"

HTTP_CACHE_CONTROL_NO_STORE: Final[str] = "no-store"


AI_CONVERSATION_PURGE_MAX_BATCHES: Final[int] = 10


# Distributed AI generation reservation limits
AI_GENERATION_DEADLINE_SECONDS: Final[int] = 600

AI_GENERATION_LEASE_SECONDS: Final[int] = AI_GENERATION_DEADLINE_SECONDS + 60


# AI usage reporting limits
AI_USAGE_REPORT_DEFAULT_DAYS: Final[int] = 30
AI_USAGE_REPORT_MAX_DAYS: Final[int] = 90
