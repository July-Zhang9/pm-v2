"""Pipeline DSL — JSON-based flow definition."""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class NodeDef(BaseModel):
    id: str
    type: str  # source / transform / script / llm / output
    name: str = ""
    params: Dict[str, Any] = Field(default_factory=dict)
    on_error: str = "stop"  # stop / skip


class EdgeDef(BaseModel):
    from_node: str = Field(alias="from")
    to: str

    model_config = {"populate_by_name": True}


class PipelineDefinition(BaseModel):
    version: str = "1.0"
    nodes: List[NodeDef] = Field(default_factory=list)
    edges: List[EdgeDef] = Field(default_factory=list)
    context: Dict[str, Any] = Field(default_factory=dict)


# ── Context passed between nodes during execution ─────────────────

from dataclasses import dataclass, field
import logging


@dataclass
class NodeResult:
    node_id: str
    status: str  # success / failed / skipped
    output: Any = None
    error: Optional[str] = None
    duration_ms: int = 0


@dataclass
class Context:
    run_id: int
    trace_id: str
    vars: Dict[str, Any] = field(default_factory=dict)
    secrets: Dict[str, str] = field(default_factory=dict)
    node_outputs: Dict[str, Any] = field(default_factory=dict)
    log: Optional[logging.Logger] = None
