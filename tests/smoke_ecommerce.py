"""Smoke test — verifies the end-to-end ecommerce daily report flow."""
import json
import pytest
from pathlib import Path


@pytest.mark.asyncio
async def test_health_check():
    """Verify /healthz returns OK."""
    from httpx import ASGITransport, AsyncClient
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/healthz")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_login():
    """Verify login works."""
    from httpx import ASGITransport, AsyncClient
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # First get login page
        resp = await client.get("/login")
        assert resp.status_code == 200
        assert "登录" in resp.text


@pytest.mark.asyncio
async def test_pipeline_dsl_validation():
    """Verify DSL validator catches errors."""
    from app.pipelines.validator import validator
    from app.pipelines.dsl import PipelineDefinition, NodeDef, EdgeDef

    # Valid pipeline
    valid_def = PipelineDefinition(
        nodes=[
            NodeDef(id="n1", type="source", params={"datasource_id": 1}),
            NodeDef(id="n2", type="output", params={"template_code": "test"}),
        ],
        edges=[EdgeDef(from_node="n1", to="n2")],
    )
    result = validator.validate(valid_def)
    assert result.valid, f"Expected valid but got: {result.errors}"

    # Invalid: cycle
    cycle_def = PipelineDefinition(
        nodes=[
            NodeDef(id="n1", type="source"),
            NodeDef(id="n2", type="output"),
        ],
        edges=[
            EdgeDef(from_node="n1", to="n2"),
            EdgeDef(from_node="n2", to="n1"),
        ],
    )
    result = validator.validate(cycle_def)
    assert not result.valid
    assert any("cycle" in e.lower() or "Cycle" in e for e in result.errors)


@pytest.mark.asyncio
async def test_script_sandbox():
    """Verify script sandbox executes valid code and rejects dangerous imports."""
    from app.sandbox.runner import sandbox_runner, ScriptValidator

    # Valid script
    result = await sandbox_runner.test(
        'import json\nimport math\nresult = {"sum": 1 + 1, "pi": math.pi}\nprint("RESULT: " + json.dumps(result))',
        {"vars": {}},
    )
    assert result.status == "success"
    parsed = json.loads(result.stdout)
    assert parsed["sum"] == 2

    # Dangerous import
    validator = ScriptValidator()
    ok, err = validator.validate("import os\nos.system('rm -rf /')")
    assert not ok
    assert "os" in err.lower()


@pytest.mark.asyncio
async def test_datasource_registry():
    """Verify data source registry works."""
    from app.datasources.registry import DATASOURCE_REGISTRY, get_source_class

    assert "excel_upload" in DATASOURCE_REGISTRY
    assert "csv_upload" in DATASOURCE_REGISTRY
    assert "excel_ysb" in DATASOURCE_REGISTRY

    cls = get_source_class("excel_ysb")
    assert cls.type == "excel_ysb"


@pytest.mark.asyncio
async def test_webhook_cipher():
    """Verify webhook URL encryption/decryption."""
    from app.notify.pusher import WebhookCipher

    cipher = WebhookCipher()
    test_url = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=test-key-123"

    encrypted = cipher.encrypt(test_url)
    assert encrypted != test_url

    decrypted = cipher.decrypt(encrypted)
    assert decrypted == test_url

    masked = cipher.mask(encrypted)
    assert "key=***" in masked


@pytest.mark.asyncio
async def test_template_renderer():
    """Verify Jinja2 template rendering."""
    from app.notify.pusher import TemplateRenderer

    renderer = TemplateRenderer()
    template = "## 日报\n今日GMV: {{ gmv }}\n{% if alert %}⚠️ 预警{% endif %}"

    result = renderer.render(template, {"gmv": 12345, "alert": True})
    assert "12345" in result
    assert "预警" in result

    result2 = renderer.render(template, {"gmv": 100, "alert": False})
    assert "100" in result2
    assert "预警" not in result2


@pytest.mark.asyncio
async def test_llm_cache():
    """Verify prompt caching works."""
    from app.llm.client import MessageCache

    cache = MessageCache(ttl_sec=86400)
    test_hash = "abc123"
    test_value = {"content": "test response"}

    # Not in cache
    assert cache.get(test_hash) is None

    # Set and get
    cache.set(test_hash, test_value)
    assert cache.get(test_hash) == test_value


@pytest.mark.asyncio
async def test_binding_resolver():
    """Verify binding resolution with mock data."""
    from app.notify.pusher import BindingResolver

    resolver = BindingResolver()
    bots = await resolver.resolve(dept_id=999)  # Non-existent dept
    assert bots == []  # Should return empty, not crash
