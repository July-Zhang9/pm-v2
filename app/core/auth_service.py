"""Authentication service: login, password management, session handling."""
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from itsdangerous import URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_models import AuditLog, User, UserRole
from app.core.errors import AuthenticationError, ValidationError
from app.core.settings import settings


class UserContext:
    """Lightweight user context passed through dependencies."""
    def __init__(self, user: User):
        self.id = user.id
        self.username = user.username
        self.display_name = user.display_name
        self.is_active = user.is_active
        self.must_change_password = user.must_change_password
        self.role_codes: list[str] = [r.code for r in user.roles]
        self._permissions: set[str] = set()

    @property
    def is_admin(self) -> bool:
        return "admin" in self.role_codes

    def has_permission(self, code: str) -> bool:
        if self.is_admin:
            return True
        return code in self._permissions


class AuthService:
    SESSION_TTL_HOURS = 8

    def __init__(self):
        self._serializer = URLSafeTimedSerializer(settings.secret_key)

    # ── Password helpers ──────────────────────────────────────────

    @staticmethod
    def hash_password(password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    @staticmethod
    def verify_password(password: str, password_hash: str) -> bool:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))

    # ── Session helpers ───────────────────────────────────────────

    def create_session_token(self, user_id: int) -> str:
        return self._serializer.dumps(str(user_id))

    def load_session_token(self, token: str) -> Optional[int]:
        try:
            user_id = self._serializer.loads(token, max_age=self.SESSION_TTL_HOURS * 3600)
            return int(user_id)
        except Exception:
            return None

    # ── Auth operations ───────────────────────────────────────────

    async def login(self, db: AsyncSession, username: str, password: str) -> User:
        result = await db.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()

        if not user or not user.is_active:
            raise AuthenticationError("Invalid username or password")
        if not self.verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid username or password")

        user.last_login_at = datetime.utcnow()
        await db.flush()

        # Load permissions
        return user

    async def change_password(
        self, db: AsyncSession, user_id: int, old_password: str, new_password: str
    ) -> None:
        if len(new_password) < 6:
            raise ValidationError("Password must be at least 6 characters")

        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise AuthenticationError("User not found")
        if not self.verify_password(old_password, user.password_hash):
            raise AuthenticationError("Old password is incorrect")

        user.password_hash = self.hash_password(new_password)
        user.must_change_password = False
        await db.flush()

    async def get_user_context(self, db: AsyncSession, user_id: int) -> Optional[UserContext]:
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user or not user.is_active:
            return None
        ctx = UserContext(user)
        # Collect permissions from all roles
        for role in user.roles:
            for perm in role.permissions:
                ctx._permissions.add(perm.code)
        return ctx

    # ── User CRUD ─────────────────────────────────────────────────

    async def create_user(
        self, db: AsyncSession, username: str, password: str,
        display_name: str = "", must_change_password: bool = True,
        role_codes: Optional[list[str]] = None,
    ) -> User:
        # Check uniqueness
        result = await db.execute(select(User).where(User.username == username))
        if result.scalar_one_or_none():
            raise ValidationError(f"Username '{username}' already exists")

        from app.core.auth_models import Role
        user = User(
            username=username,
            password_hash=self.hash_password(password),
            display_name=display_name or username,
            must_change_password=must_change_password,
        )
        db.add(user)
        await db.flush()

        if role_codes:
            role_result = await db.execute(select(Role).where(Role.code.in_(role_codes)))
            roles = role_result.scalars().all()
            for role in roles:
                db.add(UserRole(user_id=user.id, role_id=role.id))
        else:
            # Default to "user" role
            role_result = await db.execute(select(Role).where(Role.code == "user"))
            role = role_result.scalar_one_or_none()
            if role:
                db.add(UserRole(user_id=user.id, role_id=role.id))

        await db.flush()
        return user

    async def list_users(self, db: AsyncSession) -> list[User]:
        result = await db.execute(select(User).order_by(User.username))
        return list(result.scalars().all())

    async def update_user(self, db: AsyncSession, user_id: int, **kwargs) -> User:
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise ValidationError("User not found")

        for key, value in kwargs.items():
            if hasattr(user, key) and value is not None:
                setattr(user, key, value)
        await db.flush()
        return user


# ── Audit ─────────────────────────────────────────────────────────

async def write_audit(
    db: AsyncSession,
    actor_user_id: Optional[int],
    action: str,
    resource_type: str,
    resource_id: Optional[int] = None,
    payload: Optional[str] = None,
    ip: str = "",
    ua: str = "",
) -> None:
    entry = AuditLog(
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        payload=payload,
        ip=ip,
        ua=ua,
    )
    db.add(entry)
    await db.flush()


# Singleton
auth_service = AuthService()
