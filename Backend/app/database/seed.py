from sqlalchemy import select

from app.core.config import settings
from app.core.constants import (
    DEFAULT_PERMISSIONS,
    ROLE_PERMISSION_MAP,
    ROLE_SUPER_ADMIN,
)
from app.core.security import hash_password
from app.database.session import SessionLocal
from app.models.associations import role_permissions, user_roles
from app.models.permission import Permission
from app.models.role import Role
from app.models.user import User


DEFAULT_ROLES = [
    {
        "name": "end_user",
        "description": "Regular customer using the platform.",
    },
    {
        "name": "service_provider",
        "description": "Approved service provider on the platform.",
    },
    {
        "name": "moderator",
        "description": "Moderator managing platform activities.",
    },
    {
        "name": "super_admin",
        "description": "Administrator with full system access.",
    },
]


def seed_default_data():
    db = SessionLocal()

    try:
        # 1. Seed roles
        roles_by_name: dict[str, Role] = {}
        for role_data in DEFAULT_ROLES:
            role = db.scalar(select(Role).where(Role.name == role_data["name"]))
            if role is None:
                role = Role(
                    name=role_data["name"],
                    description=role_data["description"],
                    is_system=True,
                )
                db.add(role)
                db.flush()
            roles_by_name[role.name] = role

        # 2. Seed permissions
        perms_by_name: dict[str, Permission] = {}
        for perm_name, perm_desc in DEFAULT_PERMISSIONS:
            perm = db.scalar(
                select(Permission).where(Permission.name == perm_name)
            )
            if perm is None:
                perm = Permission(name=perm_name, description=perm_desc)
                db.add(perm)
                db.flush()
            perms_by_name[perm.name] = perm

        # 3. Map role_permissions (idempotent)
        for role_name, perm_names in ROLE_PERMISSION_MAP.items():
            role = roles_by_name.get(role_name)
            if role is None:
                continue
            for perm_name in perm_names:
                perm = perms_by_name.get(perm_name)
                if perm is None:
                    continue
                exists = db.execute(
                    select(role_permissions.c.role_id).where(
                        role_permissions.c.role_id == role.id,
                        role_permissions.c.permission_id == perm.id,
                    )
                ).first()
                if exists is None:
                    db.execute(
                        role_permissions.insert().values(
                            role_id=role.id,
                            permission_id=perm.id,
                        )
                    )

        # 4. Optional bootstrap Super Admin (ONLY when env vars are explicitly set)
        if settings.admin_email and settings.admin_password:
            admin_email = settings.admin_email.strip().lower()
            admin_user = db.scalar(
                select(User).where(User.email == admin_email)
            )
            if admin_user is None:
                admin_user = User(
                    first_name=settings.admin_first_name,
                    last_name=settings.admin_last_name,
                    email=admin_email,
                    password_hash=hash_password(settings.admin_password),
                    is_active=True,
                    is_verified=True,
                    is_suspended=False,
                )
                db.add(admin_user)
                db.flush()

            super_role = roles_by_name[ROLE_SUPER_ADMIN]
            has_role = db.execute(
                select(user_roles.c.user_id).where(
                    user_roles.c.user_id == admin_user.id,
                    user_roles.c.role_id == super_role.id,
                )
            ).first()
            if has_role is None:
                db.execute(
                    user_roles.insert().values(
                        user_id=admin_user.id,
                        role_id=super_role.id,
                    )
                )
            print(f"Bootstrap super_admin ensured for: {admin_email}")

        db.commit()
        print("Default system roles and permissions seeded successfully.")

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


# Keep backwards-compatible alias
seed_default_roles = seed_default_data


if __name__ == "__main__":
    seed_default_data()
