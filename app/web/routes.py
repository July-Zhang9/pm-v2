"""Web UI routes — Jinja2 SSR with HTMX + Alpine.js."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from pathlib import Path

from app.core.auth_deps import get_current_user
from app.core.auth_service import UserContext

templates_dir = Path(__file__).parent / "templates"

# ── Custom template rendering (avoids Jinja2 FileSystemLoader Python 3.14 bug) ──

from jinja2 import Environment, BaseLoader, TemplateNotFound, meta

class _MemoryLoader(BaseLoader):
    """Load templates from a preloaded dict — avoids FileSystemLoader Python 3.14 issue."""
    def __init__(self, templates: dict):
        self._templates = templates

    def get_source(self, environment, template):
        if template not in self._templates:
            raise TemplateNotFound(template)
        return self._templates[template], template, lambda: True

    def list_templates(self):
        return list(self._templates.keys())

def _load_all_templates(root: Path) -> dict:
    """Recursively load all .html templates from root into a dict."""
    result = {}
    for f in root.rglob("*.html"):
        rel = str(f.relative_to(root)).replace("\\", "/")
        result[rel] = f.read_text(encoding="utf-8")
    return result

_tpl_cache = _load_all_templates(templates_dir)
_env = Environment(loader=_MemoryLoader(_tpl_cache), autoescape=True)

def render(name: str, context: dict) -> HTMLResponse:
    template = _env.get_template(name)
    html = template.render(**context)
    return HTMLResponse(content=html)

web_router = APIRouter(tags=["web"])


# ── Public pages ──────────────────────────────────────────────────

@web_router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return render("pages/login.html", {"request": request})


# ── Authenticated pages ───────────────────────────────────────────

@web_router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/dashboard.html", {
        "request": request, "user": user, "page_title": "仪表盘",
    })


@web_router.get("/admin/users", response_class=HTMLResponse)
async def users_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/users.html", {
        "request": request, "user": user, "page_title": "用户管理",
    })


@web_router.get("/admin/datasources", response_class=HTMLResponse)
async def datasources_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/datasources.html", {
        "request": request, "user": user, "page_title": "数据源管理",
    })


@web_router.get("/admin/pipelines", response_class=HTMLResponse)
async def pipelines_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/pipelines.html", {
        "request": request, "user": user, "page_title": "流程管理",
    })


@web_router.get("/admin/scripts", response_class=HTMLResponse)
async def scripts_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/scripts.html", {
        "request": request, "user": user, "page_title": "脚本管理",
    })


@web_router.get("/admin/skill-sets", response_class=HTMLResponse)
async def skill_sets_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/skills.html", {
        "request": request, "user": user, "page_title": "Skill 管理",
    })


@web_router.get("/admin/schedules", response_class=HTMLResponse)
async def schedules_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/schedules.html", {
        "request": request, "user": user, "page_title": "调度管理",
    })


@web_router.get("/admin/notifications/outbox", response_class=HTMLResponse)
async def outbox_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/outbox.html", {
        "request": request, "user": user, "page_title": "发送箱",
    })


@web_router.get("/admin/bots", response_class=HTMLResponse)
async def bots_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/bots.html", {
        "request": request, "user": user, "page_title": "机器人管理",
    })


@web_router.get("/admin/bindings", response_class=HTMLResponse)
async def bindings_page(request: Request, user: UserContext = Depends(get_current_user)):
    return render("pages/bindings.html", {
        "request": request, "user": user, "page_title": "部门绑定",
    })
