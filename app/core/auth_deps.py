"""FastAPI dependencies for authentication and authorization."""
from typing import Optional

from fastapi import Cookie, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_service import auth_service, UserContext
from app.core.db import get_db
from app.core.errors import AuthenticationError, PermissionDeniedError

SESSION_COOKIE = "pm_session"


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
    token: Optional[str] = Cookie(None, alias=SESSION_COOKIE),
) -> UserContext:
    """FastAPI dependency: extract and validate the current user from session cookie."""
    if not token:
        raise AuthenticationError("Not authenticated")

    user_id = auth_service.load_session_token(token)
    if user_id is None:
        raise AuthenticationError("Session expired or invalid")

    ctx = await auth_service.get_user_context(db, user_id)
    if ctx is None:
        raise AuthenticationError("User not found or deactivated")

    # Check must-change-password (skip for password-change and logout endpoints)
    if ctx.must_change_password:
        path = request.url.path
        if path not in ("/auth/password", "/auth/logout", "/auth/me"):
            raise AuthenticationError("Password change required")

    return ctx


def require_permission(code: str):
    """FastAPI dependency factory: require a specific permission."""
    async def checker(user: UserContext = Depends(get_current_user)):
        if not user.has_permission(code):
            raise PermissionDeniedError(f"Missing permission: {code}")
        return user
    return checker


def require_admin(user: UserContext = Depends(get_current_user)):
    """FastAPI dependency: require admin role."""
    if not user.is_admin:
        raise PermissionDeniedError("Admin role required")
    return user
