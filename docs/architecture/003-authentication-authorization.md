# ADR-003: Identity and Access Management

Status: accepted direction; remaining business rules provisional until verified.

## Context

The Copilot serves a single company's engineering department. Multiple engineering
teams are mandatory. No tenants, organisations or departments are modelled.
Use EDMS-inspired access management, implemented independently in Python.

## Decisions

- Modular monolith; each domain owns its models, repository and services.
- Teams and users have many-to-many membership. A membership can be inactive;
  leadership is represented by the existing `is_lead` field on a membership,
  not a global user flag. An archived team or inactive membership grants no access.
- Users and roles have many-to-many assignments; roles and permissions have
  many-to-many mappings. Roles are database records, not a fixed role enum.
- Role assignment scopes are `global` and `team`. Permission scopes are `global`,
  `team`, `assigned` and `own`. Permission codes use `resource:action:scope`.
  A syntactically valid code is not itself a supported application capability.
  Only application-registered codes can be seeded and enforced.
- Team assignments must bind to the same team as the resource under evaluation.
  A team assignment must never confer global authority. Scoped permissions must
  also satisfy current membership, ownership or explicit resource assignment.
  A team lead flag alone does not grant a permission. Global permissions do not
  bypass mandatory approvals or resource-specific safety rules.
- Roles marked `is_system` are intended to receive special administrative
  safeguards. The flag by itself does not enforce those safeguards.
- Use invitation-only onboarding, Argon2id password hashing, short-lived signed
  access tokens, hashed opaque rotating refresh tokens, single-use invitation
  and password reset tokens, MFA, rate limiting and session revocation.
- Deny access by default; prevent self-escalation and unauthorised delegation.
  Audit security-sensitive actions, without logging credentials or token values.
- Require explicit human approval for AI external writes. Use authorised test
  repositories until company approval; no covert individual monitoring/rankings.
- Service layer owns transactions. Use shared database infrastructure and
  module-specific repositories. Alembic manages permanent application tables.

## Provisional rules for review before activation and assignment implementation

- Ordinary engineering accounts should have at least one active membership
  before activation; system-only administrative accounts may be exempt.
- The existing `is_system_only` flag is not an authentication bypass and does
  not confer administrative rights. Active accounts still need a password under
  the current model. Define the exact administrative exemption in the service.
- Multiple active leads per team are allowed by the current schema; confirm the
  desired policy before migration constraints are finalised.
- Define global vs team role assignment uniqueness and foreign-key constraints,
  role delegation rules, and project/team ownership during their respective tasks.

## Verification and limitations

The current models cover users, teams, memberships, roles and permissions.
Assignment tables, permission evaluation, session handling, migrations and
real-database IAM constraint tests remain to be implemented. No IAM endpoint is
considered protected until its authorisation checks and negative tests pass.

## Implementation addendum — pre-AI MVP

The supplied revision 0002 and IAM relationship constraints are preserved. Revision
0003 adds sessions, action tokens, audit, projects, sprints, tasks, dependency and
GitHub ingestion models. See README and BACKEND_HANDOFF for verification and open
work. MFA is explicitly deferred. To preserve the supplied lockfile, use scrypt
and opaque digest-backed credentials for this local MVP instead of Argon2id/JWT;
these supersede those specific earlier proposals. The new APIs share a single
unit-of-work transaction rather than nesting service transactions. Administrator
issues activation/reset tokens for secure out-of-band delivery. Role management
and membership administration are reserved to the bootstrap system administrator.
Team-scoped access is enforced in the implemented API operations. The `assigned`
resource scope, distributed rate limiting, full failed-login auditing, production
identity hardening and AI write approvals are not complete. This is not a
production release.
