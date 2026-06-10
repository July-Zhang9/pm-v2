"""Built-in node runners: source, transform, script, llm, output."""
import json
import time
from abc import ABC, abstractmethod
from typing import Any, Dict

from app.pipelines.dsl import NodeDef, Context, NodeResult
from app.core.logging import get_logger

logger = get_logger(__name__)


class NodeRunner(ABC):
    node_type: str = "unknown"

    @abstractmethod
    async def execute(self, node: NodeDef, ctx: Context) -> NodeResult:
        ...


# ── Source Node ────────────────────────────────────────────────────

class SourceNode(NodeRunner):
    node_type = "source"

    async def execute(self, node: NodeDef, ctx: Context) -> NodeResult:
        """Pull data from the configured datasource."""
        start = time.perf_counter()
        try:
            datasource_id = node.params.get("datasource_id")
            if not datasource_id:
                raise ValueError("source node requires datasource_id param")

            # Defer import to avoid circular dependency
            from app.datasources.service import datasource_service
            from app.core.db import db as database

            async with database.session() as session:
                rows = await datasource_service.preview(session, datasource_id, limit=10000)

            ctx.vars["source_rows"] = rows
            ctx.vars["row_count"] = len(rows)
            ctx.node_outputs[node.id] = rows

            duration = int((time.perf_counter() - start) * 1000)
            logger.info("source_node_done", extra={"node_id": node.id, "rows": len(rows)})
            return NodeResult(node_id=node.id, status="success", output=rows, duration_ms=duration)

        except Exception as e:
            duration = int((time.perf_counter() - start) * 1000)
            logger.error("source_node_failed", extra={"node_id": node.id, "error": str(e)})
            return NodeResult(node_id=node.id, status="failed", error=str(e), duration_ms=duration)


# ── Transform Node ─────────────────────────────────────────────────

class TransformNode(NodeRunner):
    node_type = "transform"

    async def execute(self, node: NodeDef, ctx: Context) -> NodeResult:
        start = time.perf_counter()
        try:
            expr = node.params.get("expr", "")
            rows = ctx.vars.get("source_rows", [])
            if not rows and ctx.node_outputs:
                # Try to get data from the most recent upstream node
                last_key = list(ctx.node_outputs.keys())[-1]
                rows = ctx.node_outputs.get(last_key, [])

            # Execute expression on each row
            if isinstance(rows, list) and expr:
                local_vars = {"rows": rows, "result": []}
                exec(f"result = [{expr} for row in rows]", {"__builtins__": {}}, local_vars)
                rows = local_vars.get("result", rows)

            ctx.node_outputs[node.id] = rows
            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(node_id=node.id, status="success", output=rows, duration_ms=duration)

        except Exception as e:
            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(node_id=node.id, status="failed", error=str(e), duration_ms=duration)


# ── Script Node ────────────────────────────────────────────────────

class ScriptNode(NodeRunner):
    node_type = "script"

    async def execute(self, node: NodeDef, ctx: Context) -> NodeResult:
        start = time.perf_counter()
        try:
            from app.sandbox.runner import sandbox_runner

            script_id = node.params.get("script_id")
            code = node.params.get("code", "")
            input_data = {
                "vars": ctx.vars,
                "node_outputs": ctx.node_outputs,
            }

            result = await sandbox_runner.run(code, input_data, script_id=script_id)
            if result.status == "success":
                output = json.loads(result.stdout) if result.stdout else {}
                ctx.node_outputs[node.id] = output
                ctx.vars.update(output if isinstance(output, dict) else {})

            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(
                node_id=node.id,
                status=result.status if result.status == "success" else "failed",
                output=result.stdout,
                error=result.stderr or result.error,
                duration_ms=duration,
            )

        except Exception as e:
            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(node_id=node.id, status="failed", error=str(e), duration_ms=duration)


# ── LLM Node ───────────────────────────────────────────────────────

class LLMNode(NodeRunner):
    node_type = "llm"

    async def execute(self, node: NodeDef, ctx: Context) -> NodeResult:
        start = time.perf_counter()
        try:
            from app.llm.client import llm_client

            prompt = node.params.get("prompt", "")
            # Interpolate vars into prompt
            if "{{" in prompt:
                for k, v in ctx.vars.items():
                    prompt = prompt.replace(f"{{{{{k}}}}}", str(v))

            # Build messages
            messages = [{"role": "user", "content": prompt}]

            # Load skill set if configured
            skill_set_id = node.params.get("skill_set_id")
            if skill_set_id:
                try:
                    from app.skills.registry import skill_registry
                    skill_content = await skill_registry.get_injectable_content(skill_set_id)
                    if skill_content:
                        messages.insert(0, {"role": "system", "content": skill_content})
                except Exception:
                    pass  # Skill injection is best-effort

            temperature = node.params.get("temperature", 0.7)
            response = await llm_client.chat(messages, temperature=temperature)

            ctx.node_outputs[node.id] = response
            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(node_id=node.id, status="success", output=response, duration_ms=duration)

        except Exception as e:
            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(node_id=node.id, status="failed", error=str(e), duration_ms=duration)


# ── Output Node ────────────────────────────────────────────────────

class OutputNode(NodeRunner):
    node_type = "output"

    async def execute(self, node: NodeDef, ctx: Context) -> NodeResult:
        start = time.perf_counter()
        try:
            template_code = node.params.get("template_code", "")
            dept_id = node.params.get("dept_id", 0)

            # Collect data from all upstream nodes
            all_output = ctx.node_outputs

            # If template_code is specified, create an outbox entry
            if template_code:
                try:
                    from app.notify.pusher import create_outbox_entry
                    from app.core.db import db as database

                    async with database.session() as session:
                        await create_outbox_entry(
                            session,
                            run_id=ctx.run_id,
                            template_code=template_code,
                            payload=all_output,
                            dept_id=dept_id,
                        )
                except Exception:
                    pass  # Notify module may not be available yet

            ctx.node_outputs[node.id] = {"status": "ok", "template": template_code}
            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(node_id=node.id, status="success", output=all_output, duration_ms=duration)

        except Exception as e:
            duration = int((time.perf_counter() - start) * 1000)
            return NodeResult(node_id=node.id, status="failed", error=str(e), duration_ms=duration)


# ── Registry ───────────────────────────────────────────────────────

NODE_REGISTRY: Dict[str, NodeRunner] = {
    "source": SourceNode(),
    "transform": TransformNode(),
    "script": ScriptNode(),
    "llm": LLMNode(),
    "output": OutputNode(),
}


def get_node_runner(node_type: str) -> NodeRunner:
    runner = NODE_REGISTRY.get(node_type)
    if not runner:
        raise ValueError(f"Unknown node type: {node_type}")
    return runner
