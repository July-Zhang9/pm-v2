"""DAG validator — validates pipeline definition JSON."""
from typing import List
from collections import defaultdict, deque

from app.pipelines.dsl import PipelineDefinition


class ValidationResult:
    def __init__(self):
        self.valid: bool = True
        self.errors: List[str] = []
        self.warnings: List[str] = []

    def add_error(self, msg: str):
        self.valid = False
        self.errors.append(msg)

    def add_warning(self, msg: str):
        self.warnings.append(msg)

    def to_dict(self) -> dict:
        return {
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
        }


class DAGValidator:
    """Validates a PipelineDefinition."""

    VALID_NODE_TYPES = {"source", "transform", "script", "llm", "output"}

    def validate(self, definition: PipelineDefinition) -> ValidationResult:
        result = ValidationResult()

        nodes = definition.nodes
        edges = definition.edges

        if not nodes:
            result.add_error("Pipeline must have at least one node")
            return result

        # 1. Node IDs must be unique
        node_ids = set()
        for node in nodes:
            if node.id in node_ids:
                result.add_error(f"Duplicate node ID: {node.id}")
            node_ids.add(node.id)

        # 2. Node types must be valid
        for node in nodes:
            if node.type not in self.VALID_NODE_TYPES:
                result.add_error(f"Invalid node type '{node.type}' for node {node.id}")

        # 3. Edges must reference existing nodes
        for edge in edges:
            from_id = edge.from_node
            to_id = edge.to
            if from_id not in node_ids:
                result.add_error(f"Edge 'from' references unknown node: {from_id}")
            if to_id not in node_ids:
                result.add_error(f"Edge 'to' references unknown node: {to_id}")

        # 4. Cycle detection (topological sort)
        if node_ids and not result.errors:
            self._check_cycles(node_ids, edges, result)

        # 5. Source node must exist and have no incoming edges
        sources = [n for n in nodes if n.type == "source"]
        if not sources:
            result.add_warning("No 'source' node found — pipeline may have no data input")

        # 6. Output node should exist
        outputs = [n for n in nodes if n.type == "output"]
        if not outputs:
            result.add_warning("No 'output' node found — pipeline produces no output")

        # 7. Warn about orphan nodes (not connected to anything)
        connected = set()
        for edge in edges:
            connected.add(edge.from_node)
            connected.add(edge.to)
        orphans = [n.id for n in nodes if n.id not in connected]
        if orphans:
            result.add_warning(f"Orphan nodes (not connected): {', '.join(orphans)}")

        return result

    def _check_cycles(self, node_ids: set, edges, result: ValidationResult):
        """Detect cycles using Kahn's algorithm for topological sorting."""
        in_degree = defaultdict(int)
        adj = defaultdict(list)

        for node_id in node_ids:
            in_degree[node_id] = 0

        for edge in edges:
            adj[edge.from_node].append(edge.to)
            in_degree[edge.to] += 1

        queue = deque([nid for nid in node_ids if in_degree[nid] == 0])
        visited = 0

        while queue:
            node = queue.popleft()
            visited += 1
            for neighbor in adj[node]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if visited != len(node_ids):
            # Find nodes in cycles
            cycle_nodes = [nid for nid in node_ids if in_degree[nid] > 0]
            result.add_error(f"Cycle detected involving nodes: {', '.join(cycle_nodes)}")


validator = DAGValidator()
