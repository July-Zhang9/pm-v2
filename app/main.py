"""FastAPI application entry point."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Form, Request
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import settings
from app.core.logging import setup_logging, get_logger
from app.core.db import db, Base, get_db
from app.core.errors import setup_exception_handlers, PermissionDeniedError, ValidationError
from app.core.auth_service import auth_service, UserContext
from app.core.auth_deps import get_current_user, SESSION_COOKIE

# Import all models so Base.metadata is complete for table creation
import app.core.auth_models  # noqa: F401
import app.datasources.models  # noqa: F401
import app.pipelines.models  # noqa: F401
import app.notify.models  # noqa: F401
import app.skills.models  # noqa: F401
import app.scheduler.models  # noqa: F401

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown lifecycle."""
    # Startup
    setup_logging()
    logger.info("app_starting", extra={"env": "dev" if settings.debug else "prod"})

    # Ensure data directories
    for d in ["data/excel", "data/skills", "data/logs"]:
        Path(d).mkdir(parents=True, exist_ok=True)

    await db.connect()

    # Create tables (dev convenience; prod uses Alembic)
    if settings.debug:
        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("db_tables_created")

    # Seed default roles & admin user
    await _seed_defaults()
    logger.info("app_started")

    yield

    # Shutdown
    await db.disconnect()
    logger.info("app_stopped")


async def _seed_defaults() -> None:
    """Insert default roles, permissions, and admin user if missing."""
    from sqlalchemy import select
    from app.core.auth_models import Role, Permission, RolePermission, User, UserRole
    from app.core.auth_service import auth_service

    async with db.session() as session:
        # Roles
        existing = await session.execute(select(Role).limit(1))
        if existing.first():
            return  # Already seeded

        roles = {
            "admin": Role(code="admin", name="Administrator", description="Full access"),
            "user": Role(code="user", name="User", description="Standard user"),
        }
        for r in roles.values():
            session.add(r)
        await session.flush()

        # Permissions
        perm_codes = [
            ("user.create", "Create users"),
            ("user.read", "View users"),
            ("user.update", "Edit users"),
            ("user.delete", "Delete users"),
            ("datasource.create", "Create data sources"),
            ("datasource.read", "View data sources"),
            ("datasource.update", "Edit data sources"),
            ("datasource.delete", "Delete data sources"),
            ("datasource.run", "Run data sources"),
            ("pipeline.create", "Create pipelines"),
            ("pipeline.read", "View pipelines"),
            ("pipeline.update", "Edit pipelines"),
            ("pipeline.publish", "Publish pipelines"),
            ("pipeline.run", "Run pipelines"),
            ("script.create", "Create scripts"),
            ("script.read", "View scripts"),
            ("script.update", "Edit scripts"),
            ("script.test", "Test scripts"),
            ("llm.use", "Use LLM"),
            ("llm.read", "View LLM usage"),
            ("skill.create", "Create skills"),
            ("skill.read", "View skills"),
            ("skill.update", "Edit skills"),
            ("skill.publish", "Publish skills"),
            ("schedule.create", "Create schedules"),
            ("schedule.read", "View schedules"),
            ("schedule.update", "Edit schedules"),
            ("schedule.run", "Run schedules manually"),
            ("notify.create", "Create notification templates"),
            ("notify.read", "View notifications"),
            ("notify.update", "Edit notification templates"),
            ("notify.retry", "Retry failed notifications"),
            ("bot.create", "Create bots"),
            ("bot.read", "View bots"),
            ("bot.update", "Edit bots"),
            ("bot.delete", "Delete bots"),
        ]
        perms = {}
        for code, desc in perm_codes:
            p = Permission(code=code, description=desc)
            session.add(p)
            perms[code] = p
        await session.flush()

        # Assign all permissions to admin role
        for p in perms.values():
            session.add(RolePermission(role_id=roles["admin"].id, permission_id=p.id))

        # Assign read permissions to user role
        read_perms = [c for c, _ in perm_codes if ".read" in c or c in ("llm.use", "script.test", "notify.retry")]
        for code in read_perms:
            if code in perms:
                session.add(RolePermission(role_id=roles["user"].id, permission_id=perms[code].id))
        await session.flush()

        # Default admin user
        import secrets
        admin_password = secrets.token_urlsafe(12)
        admin_user = User(
            username="admin",
            password_hash=auth_service.hash_password(admin_password),
            display_name="Admin",
            must_change_password=True,
            is_active=True,
        )
        session.add(admin_user)
        await session.flush()
        session.add(UserRole(user_id=admin_user.id, role_id=roles["admin"].id))
        await session.flush()

        # Print admin password to console (only in dev)
        print(f"\n{'='*60}")
        print(f"  Default admin created: admin / {admin_password}")
        print(f"  You will be prompted to change password on first login.")
        print(f"{'='*60}\n")


# ── Create FastAPI app ────────────────────────────────────────────

app = FastAPI(
    title="PM-V2",
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.debug else None,
    redoc_url=None,
)

# Exception handlers
setup_exception_handlers(app)

# Static files
static_dir = Path(__file__).parent / "web" / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


# ── Health endpoints ──────────────────────────────────────────────

@app.get("/healthz", tags=["health"])
async def healthz():
    import time
    return {"status": "ok", "uptime_sec": time.process_time()}


@app.get("/readyz", tags=["health"])
async def readyz():
    db_ok = await db.ping()
    if not db_ok:
        return {"status": "not ready", "db": "unreachable"}, 503
    return {"status": "ready", "db": "ok"}


# ── Auth routes ───────────────────────────────────────────────────

auth_router = APIRouter(prefix="/auth", tags=["auth"])


@auth_router.post("/login")
async def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    user = await auth_service.login(db, username, password)
    token = auth_service.create_session_token(user.id)

    # For API requests, return JSON
    if "application/json" in request.headers.get("accept", ""):
        return {"user": {"id": user.id, "username": user.username, "display_name": user.display_name}}

    # For browser, set cookie and redirect
    resp = RedirectResponse(url="/", status_code=303)
    resp.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        max_age=auth_service.SESSION_TTL_HOURS * 3600,
        samesite="lax",
    )
    return resp


@auth_router.post("/logout")
async def logout():
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie(SESSION_COOKIE)
    return resp


@auth_router.get("/me")
async def me(user: UserContext = Depends(get_current_user)):
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "roles": user.role_codes,
        "must_change_password": user.must_change_password,
    }


@auth_router.post("/password")
async def change_password(
    old_password: str = Form(...),
    new_password: str = Form(...),
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await auth_service.change_password(db, user.id, old_password, new_password)
    return {"message": "Password changed"}


# ── Admin user routes ─────────────────────────────────────────────

admin_router = APIRouter(prefix="/admin", tags=["admin"])


@admin_router.get("/users")
async def list_users(
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    if not user.is_admin:
        raise PermissionDeniedError()
    users = await auth_service.list_users(db)
    return {
        "users": [
            {"id": u.id, "username": u.username, "display_name": u.display_name,
             "is_active": u.is_active, "roles": [r.code for r in u.roles],
             "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None}
            for u in users
        ]
    }


@admin_router.post("/users")
async def create_user(
    username: str = Form(...),
    password: str = Form(...),
    display_name: str = Form(""),
    role: str = Form("user"),
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    if not user.is_admin:
        raise PermissionDeniedError()
    new_user = await auth_service.create_user(
        db, username, password, display_name, must_change_password=True, role_codes=[role],
    )
    from app.core.auth_service import write_audit
    await write_audit(db, user.id, "user.create", "user", new_user.id)
    return {"user": {"id": new_user.id, "username": new_user.username}}


@admin_router.post("/users/{user_id}/toggle-active")
async def toggle_user_active(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    user: UserContext = Depends(get_current_user),
):
    if not user.is_admin:
        raise PermissionDeniedError()
    from sqlalchemy import select
    from app.core.auth_models import User as UserModel
    result = await db.execute(select(UserModel).where(UserModel.id == user_id))
    target = result.scalar_one_or_none()
    if not target:
        raise ValidationError("User not found")
    target.is_active = not target.is_active
    await db.flush()
    from app.core.auth_service import write_audit
    await write_audit(db, user.id, "user.toggle_active", "user", user_id)
    return {"message": "ok", "is_active": target.is_active}


# Register routers
app.include_router(auth_router)
app.include_router(admin_router)


# ── Web UI routes ─────────────────────────────────────────────────

from app.web.routes import web_router
app.include_router(web_router)


# ── Module routers ─────────────────────────────────────────────────

from app.datasources.routes import datasource_router
app.include_router(datasource_router)

from app.pipelines.routes import pipeline_router, script_router
app.include_router(pipeline_router)
app.include_router(script_router)

from app.skills.routes import skill_router
app.include_router(skill_router)

from app.scheduler.routes import scheduler_router
app.include_router(scheduler_router)

from app.notify.routes import notify_router, bot_router, binding_router
app.include_router(notify_router)
app.include_router(bot_router)
app.include_router(binding_router)

# Scheduler startup
@app.on_event("startup")
async def start_scheduler():
    try:
        from app.scheduler.service import scheduler_service
        await scheduler_service.start()
    except Exception as e:
        logger.warning("scheduler_startup_failed", extra={"error": str(e)})

@app.on_event("shutdown")
async def stop_scheduler():
    try:
        from app.scheduler.service import scheduler_service
        await scheduler_service.stop()
    except Exception:
        pass
