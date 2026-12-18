# Backend handoff — pre-AI MVP

## Source baseline
The supplied ZIP had IAM models and migration 0002, a shared async repository, CI, health/readiness endpoints, and 175 existing unit tests plus eight integration tests. No repository/service implementation from Task 3.7 was present. Existing files and migrations were preserved except necessary router and model registry wiring, shared constants, and documentation.

## Implementation map
- `auth`: scrypt hashing, opaque digest-backed access/refresh sessions, invite/recovery tokens, login/activation/reset/logout, rate limiter, interactive bootstrap.
- `users`, `teams`, `roles`, `permissions`: scoped repository/service APIs and explicit response schemas; role and membership management restricted to system admin; seeded permission catalogue.
- `audit`: persistent mutation audit entries, protected read API.
- `projects`, `tasks`: team-owned projects, sprints, task creation/assignment/status, dependency graph and cycle check.
- `github`: authorized registration, bounded manual read-only API ingestion, PostgreSQL upsert, protected item listing.
- `intelligence`: authorized aggregate project snapshot for future AI tools.
- `migrations/versions/0003_backend_foundation.py`: nine new tables (16 application tables total).

## Verification in build environment
- Python 3.13.5: compilation passed, application imports, OpenAPI generated with 32 distinct paths.
- Existing lockfile checked offline (`uv lock --check --offline`): resolved 60 packages.
- PostgreSQL migration SQL generated in offline mode from 0002 to 0003. No real migration applied here.
- 14 new unit test cases passed. Full suite: 184 passed, 9 skipped, 3 failed and 2 errors (all five failures/errors are missing Psycopg in this environment). The new end-to-end PostgreSQL test and prior eight integration tests were not run here.
- Docker, Psycopg, Ruff and Mypy unavailable. The expanded backend has not passed full regression, formatting, static typing or the 90% coverage gate. Do not describe it as production-ready. No live GitHub API request was made.

## Next actions
1. Review source, run the README setup and migrations, run all local verification gates. Fix Ruff/Mypy results and add coverage for real service/router error paths before release.
2. Verify end-to-end flows, cross-team denial, token rotation, action-token replay, account suspension, and GitHub fetch failures using authorized test data. Add concurrency and revocation tests.
3. Use the existing `IntelligenceService.snapshot()` as the first read-only, permission-checked data tool for the AI Copilot. Preserve user and resource authorization in every future AI call. Add sprint analytics and ingestion scheduling when needed. Do not enable external writes until an approval workflow has been implemented and tested.
4. Defer MFA as requested; re-evaluate MFA and enterprise identity before production adoption.

## References
- OWASP password storage: https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html
- GitHub REST pagination: https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api
