# AI Engineering Operations Copilot

Internal, single-company engineering operations platform. This archive extends the supplied Phase 3.6 code into a **pre-AI backend MVP**, not a production-certified implementation of the entire PRD. No tenants, organisations or departments. Engineering teams are required for ordinary active users; system-only bootstrap administrator is exempt. MFA is deliberately deferred.

## Local setup (Windows Git Bash)

1. Back up your current branch and preserve `.git`, `.env`, `.env.postgres`, and the development database volume. Extract the archive to a separate directory first and review the source diff. Copy the source files into your existing `feat/authentication-authorization` working tree only after review. No commit or push is required.
2. If starting in a clean directory, copy `.env.example` to `.env` and `postgres.env.example` to `.env.postgres`. Set a strong local PostgreSQL password; never copy actual credentials into an archive. If keeping the existing database, use its actual configured password (changing the env file alone does not change PostgreSQL's password).
3. Run:

```bash
uv sync --locked --dev --python 3.13
uv run --locked ruff check . --fix
uv run --locked ruff format .
uv run --locked mypy
uv run --locked python -m pytest -q
docker compose --env-file .env.postgres up -d --wait
uv run --locked alembic current
uv run --locked alembic upgrade 0002:0003 --sql
uv run --locked alembic upgrade head
uv run --locked alembic check
```

Revision 0003 adds nine tables. Review the migration SQL and back up any existing database before upgrading. Never downgrade the development database for testing. The original revisions 0001 and 0002 are retained.

4. Provision the initial administrator and seed the permission catalogue and roles once. Password entry is interactive and hidden. Use an authorized test email and a new strong password of at least 15 characters.

```bash
uv run --locked python -m app.modules.auth.bootstrap
uv run --locked uvicorn app.main:app --loop asyncio:SelectorEventLoop --host 127.0.0.1 --port 8000 --no-access-log
```

Open http://127.0.0.1:8000/docs. Login at `/api/v1/auth/login`, then click Authorize and enter the access token (not the refresh token). All protected routes evaluate current roles and team membership. Token responses are sensitive; do not share them or store them in source control. This MVP returns bearer credentials in JSON for local API testing; production browser credential storage and HTTPS require additional work.

## Suggested Swagger sequence

1. POST `/api/v1/teams`: e.g. `{"name":"Backend Engineering","slug":"backend-engineering"}`.
2. POST `/api/v1/users`: email, optional display_name, and team_id. The administrator receives a short-lived activation token; deliver it securely out of band. No email is sent automatically. GET `/api/v1/roles` and POST `/api/v1/users/{user_id}/roles` to assign a team role, passing its role_id and the same team_id.
3. POST `/api/v1/auth/activate`: token and a new password. Log in as the invited user. Pending, suspended, and deactivated accounts cannot log in. Ordinary users must have active team membership.
4. Administrator or authorized lead creates a project, sprint and task; assign an active team member. An engineer with the seeded role can update own assigned tasks. Dependencies must stay inside the project, and dependency cycles are rejected.
5. GET `/api/v1/projects/{project_id}/snapshot` to obtain authorized, structured project facts for the upcoming AI phase. GitHub values are null until a successful authorized sync, and `github_last_synced_at` indicates freshness. No individual performance scores.
6. POST `/api/v1/auth/refresh` rotates both credentials. POST `/api/v1/auth/logout` revokes the session. Admin password reset and reinvitation endpoints issue a single-use token, not an automatic email.

## GitHub (read-only, explicit authorized repositories)

Register one authorized repository per project with POST `/api/v1/projects/{project_id}/github/repository`. Only the bootstrap system administrator can register or sync repositories. Use public test repositories or repositories for which your organization has explicitly approved access. For approved private repositories, set `ENGOPS_GITHUB_TOKEN` in the process environment using a least-privilege read-only credential; never put it in a URL, `.env` tracked file, screenshot, or API payload. The API uses fixed `api.github.com` HTTPS endpoints, does not follow redirects, and does not write to GitHub. Manual sync fetches issue and PR metadata (GitHub lists pull requests in its issue endpoint), caps at 10 pages of 100 items, and upserts by repository/number/kind. It does not ingest source code, issue bodies, author identities, commits, review details, or webhook events. A capped or failed sync raises an error rather than claiming success. Deleted/transferred source items are not reconciled; snapshot counts are cached facts, not real-time GitHub totals.

## Integration verification (disposable DB only)

```bash
docker compose -f compose.test.yaml up -d --wait
export ENGOPS_RUN_DB_INTEGRATION=1
uv run --locked python -m pytest tests/integration -v
uv run --locked pre-commit run --all-files --verbose
unset ENGOPS_RUN_DB_INTEGRATION
docker compose -f compose.test.yaml down -v
uv run --locked pre-commit run --all-files --verbose
```

The new API smoke test resets the dedicated integration schema after checking its database name, user and port. Do not point this test at development or production. Existing 90% coverage gate is retained unchanged; additional tests are needed to reach it for the expanded backend. Run lint, formatting and Mypy locally; these tools were unavailable in the build environment.

## Design notes and remaining work

- Source is a modular monolith with module repositories; a shared unit-of-work dependency manages one transaction per API operation (auth and mutation share that transaction). Internal service calls do not independently commit. PostgreSQL constraints remain the final integrity guard.
- To retain the supplied `uv.lock` without adding unresolvable packages in the build environment, this MVP uses standard-library scrypt (N=2^17, r=8, p=1) rather than Argon2id, and random opaque access/refresh credentials rather than JWT. Only SHA-256 token digests are stored; access expires after 15 minutes, refresh after seven days total. Rotation invalidates prior access and refresh credentials; token-family reuse detection is not implemented. Email validation is intentionally limited to normal ASCII mailbox syntax. These are explicit changes from the initial ADR, not claims of full standards coverage.
- Role configuration and membership administration are restricted to the bootstrap system administrator to avoid privilege delegation risks. Roles are database-driven and configurable. Team-scoped grants are bounded by current active membership. The `assigned` permission scope is retained in existing enum/model validation but not yet registered for resource-level assignment policies; projects use team ownership and tasks use own-assignee checks. Team lead flags alone confer no access.
- Audit records capture successful security-sensitive mutations. Failed-login durable audit, tamper-evident logging, automated email delivery, distributed rate limiting, password breach checks, security review, SSO, MFA, token-family detection and production browser/session hardening remain open. The rate limiter is process-local. Do not expose this development server publicly.
- GitHub webhooks, scheduled Redis/RQ/APScheduler jobs, incremental watermarks and reconciliation, comprehensive PR/commit metrics, approvals for AI external writes, report delivery, and all LangChain/LangGraph/RAG/AI agents remain later work. No AI write endpoints exist. Only approved non-sensitive data should be sent to future AI services.
- The complete PRD is not claimed finished. See `docs/BACKEND_HANDOFF.md` for verification and next steps. No GitHub push, deployment or remote changes were performed.
