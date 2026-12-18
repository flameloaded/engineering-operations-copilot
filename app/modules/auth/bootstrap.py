import asyncio
from getpass import getpass

from sqlalchemy import select, text

from app.db.config import DatabaseSettings
from app.db.engine import build_database_engine
from app.db.model_registry import metadata
from app.db.session import build_session_factory
from app.modules.audit.service import record
from app.modules.auth.service import password_hash
from app.modules.permissions.models import Permission
from app.modules.permissions.policy import PERMISSION_CODES
from app.modules.roles.enums import RoleAssignmentScope
from app.modules.roles.models import Role, RolePermission, UserRole
from app.modules.users.enums import UserStatus
from app.modules.users.models import User
from app.modules.users.validators import normalize_email
from app.shared.constants import SYSTEM_ADMIN_ROLE


async def bootstrap(
    email: str, password: str, *, settings: DatabaseSettings | None = None
) -> None:
    engine = build_database_engine(settings or DatabaseSettings())
    try:
        factory = build_session_factory(engine)
        async with factory.begin() as session:
            # Prevent two concurrent initial administrator provisioning operations.
            await session.execute(text("SELECT pg_advisory_xact_lock(728013)"))
            if (
                await session.scalar(
                    select(Role.id).where(Role.key == SYSTEM_ADMIN_ROLE)
                )
                is not None
            ):
                raise RuntimeError(
                    "Initial administrator already provisioned; do not rerun."
                )
            admin = User(
                email=normalize_email(email),
                display_name="System Administrator",
                password_hash=await password_hash(password),
                status=UserStatus.ACTIVE,
                is_system_only=True,
            )
            session.add(admin)
            await session.flush()
            permissions = {
                p.code: p for p in (await session.scalars(select(Permission))).all()
            }
            for code in sorted(PERMISSION_CODES):
                if code not in permissions:
                    p = Permission(code=code)
                    session.add(p)
                    permissions[code] = p
            admin_role = Role(
                key=SYSTEM_ADMIN_ROLE,
                name="System Administrator",
                assignment_scope=RoleAssignmentScope.GLOBAL,
                is_system=True,
            )
            session.add(admin_role)
            await session.flush()
            session.add_all(
                [
                    RolePermission(
                        role_id=admin_role.id, permission_id=permissions[code].id
                    )
                    for code in PERMISSION_CODES
                    if code.endswith(":global")
                ]
            )
            session.add(
                UserRole(
                    user_id=admin.id,
                    role_id=admin_role.id,
                    assignment_scope=RoleAssignmentScope.GLOBAL,
                )
            )
            for key, name, codes in [
                (
                    "team_lead",
                    "Team Lead",
                    {code for code in PERMISSION_CODES if code.endswith(":team")}
                    | {"task:update:own"},
                ),
                (
                    "engineer",
                    "Engineer",
                    {
                        "team:read:team",
                        "project:read:team",
                        "task:read:team",
                        "task:update:own",
                        "github:read:team",
                        "report:read:team",
                    },
                ),
                (
                    "viewer",
                    "Viewer",
                    {
                        "team:read:team",
                        "project:read:team",
                        "task:read:team",
                        "report:read:team",
                    },
                ),
            ]:
                role = Role(
                    key=key,
                    name=name,
                    assignment_scope=RoleAssignmentScope.TEAM,
                    is_system=False,
                )
                session.add(role)
                await session.flush()
                session.add_all(
                    [
                        RolePermission(
                            role_id=role.id, permission_id=permissions[code].id
                        )
                        for code in codes
                    ]
                )
            await record(session, admin.id, "system.bootstrap", admin.id)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    assert metadata.tables  # register ORM models
    email = input("Initial administrator email: ")
    password = getpass("Password: ")
    if password != getpass("Repeat password: "):
        raise SystemExit("Passwords do not match.")
    asyncio.run(bootstrap(email, password), loop_factory=asyncio.SelectorEventLoop)
    print("Administrator and permission catalogue provisioned.")
