# Contributing to AI Engineering Operations Copilot

## 1. Project Overview

AI Engineering Operations Copilot is a modular engineering intelligence platform designed to support project management, engineering activity analysis, technical documentation, risk detection and automated reporting.

## 2. Development Environment

Required technologies:

- Python 3.13
- uv
- Git
- A suitable Python development environment

Install the project dependencies:

```bash
uv sync --locked
```

Install the local Git quality gates:

```bash
uv run --locked pre-commit install
```

## 3. Development Workflow

1. Create a feature branch.
2. Implement the required functionality.
3. Add or update automated tests.
4. Run all quality checks.
5. Review the changes.
6. Commit using a descriptive commit message.
7. Submit a pull request for review.

## 4. Coding Standards

- Use explicit type annotations in application functions.
- Follow the configured Ruff linting and formatting rules.
- Keep API routes focused on HTTP request handling.
- Separate business logic from infrastructure concerns.
- Prefer reusable components over duplicated implementations.
- Use centralised application configuration.
- Use the shared structured logging infrastructure.
- Use standard API response schemas and exception handlers.

## 5. Automated Testing

All new functionality must include meaningful automated tests.

Tests are organised into:

- Unit tests.
- Integration tests.
- End-to-end tests.

Reuse shared fixtures where appropriate. Tests must not depend on production databases, real credentials or uncontrolled external services.

Run the test suite:

```bash
uv run --locked python -m pytest
```

Run the coverage report:

```bash
uv run --locked python -m pytest --cov=app --cov-config=pyproject.toml --cov-report=term-missing --cov-report=html
```

## 6. Quality Requirements

All contributions must satisfy the following:

| Requirement | Standard |
|---|---|
| Ruff linting | Zero violations |
| Ruff formatting | All checks passed |
| Mypy | Zero application type errors |
| Automated tests | All tests passed |
| Minimum coverage | 90% |
| Preferred coverage | 95% or higher |

Run the complete quality gate:

```bash
uv run --locked pre-commit run --all-files
```

Coverage is an indicator of test completeness and must not replace meaningful assertions.

## 7. Git Commit Conventions

Use descriptive commit messages following the Conventional Commits style.

Examples:

```text
feat: implement GitHub repository integration
fix: preserve request ID during exception handling
test: add pagination boundary tests
docs: update application architecture
refactor: centralize database session management
chore: configure automated quality gates
```

## 8. Security and Privacy

- Never commit API keys, passwords, access tokens or credentials.
- Keep environment-specific secrets outside source control.
- Maintain `.env.example` without real secrets.
- Avoid logging sensitive request data.
- Use synthetic or explicitly authorised datasets during development.
- Never expose internal exception details in public API responses.
- Restrict repository access to authorised contributors.

## 9. Dependency Management

Manage dependencies using uv.

Production dependencies:

```bash
uv add package-name
```

Development dependencies:

```bash
uv add --dev package-name
```

Commit intentional changes to `pyproject.toml` and `uv.lock` together.

## 10. Pull Request Requirements

Before submitting a pull request, confirm that:

- The implementation satisfies its acceptance criteria.
- Relevant automated tests have been added or updated.
- All quality gates pass.
- Documentation reflects the changes.
- No confidential information is included.
- Significant architectural decisions are documented.

All contributions should prioritise correctness, maintainability, security and reproducibility.