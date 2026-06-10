"""Python script sandbox — subprocess isolation with AST validation and rlimit."""
import ast
import json
import os
import platform
try:
    import resource
except ImportError:
    resource = None  # Windows fallback
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

# Import whitelist — only these modules can be imported
WHITELIST_IMPORTS = {
    "pandas", "openpyxl", "datetime", "math", "re", "json",
    "itertools", "collections", "statistics", "csv", "io",
    "textwrap", "string", "decimal", "fractions", "numbers",
    "typing", "dataclasses", "enum", "functools", "operator",
}


@dataclass
class ResourceLimits:
    cpu_sec: int = 10
    mem_bytes: int = 512 * 1024 * 1024  # 512MB
    fsize_bytes: int = 10 * 1024 * 1024  # 10MB
    nproc: int = 5


@dataclass
class ScriptResult:
    status: str = "success"  # success / failed / timeout
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    duration_ms: int = 0
    truncated: bool = False


class ScriptValidator:
    """AST-based import whitelist validator."""

    def validate(self, code: str) -> tuple[bool, str]:
        """Validate code: only allowed imports. Returns (ok, error_message)."""
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            return False, f"Syntax error: {e}"

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    base = alias.name.split(".")[0]
                    if base not in WHITELIST_IMPORTS:
                        return False, f"Import not allowed: {base}"

            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    base = node.module.split(".")[0]
                    if base not in WHITELIST_IMPORTS:
                        return False, f"Import not allowed: {base}"

        return True, ""


class ScriptRunner:
    """Executes Python scripts in isolated subprocess with resource limits."""

    MAX_OUTPUT_BYTES = 1 * 1024 * 1024  # 1MB

    def __init__(self):
        self.validator = ScriptValidator()

    async def run(
        self,
        code: str,
        input_data: Dict[str, Any],
        limits: ResourceLimits = None,
        script_id: Optional[int] = None,
    ) -> ScriptResult:
        """Run a script in an isolated subprocess."""
        limits = limits or ResourceLimits()
        start = time.perf_counter()

        # Step 1: Validate code
        ok, err_msg = self.validator.validate(code)
        if not ok:
            return ScriptResult(
                status="failed",
                exit_code=-1,
                stderr=err_msg,
                error=err_msg,
                duration_ms=int((time.perf_counter() - start) * 1000),
            )

        # Step 2: Prepare input
        input_payload = {
            "input": input_data,
            "vars": input_data.get("vars", {}),
            "node_outputs": input_data.get("node_outputs", {}),
        }

        # Step 3: Write to temp file and execute
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".py", delete=False, encoding="utf-8"
            ) as f:
                f.write(code)
                tmp_path = Path(f.name)

            result = await self._execute_subprocess(tmp_path, input_payload, limits)

        finally:
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        result.duration_ms = int((time.perf_counter() - start) * 1000)
        return result

    async def _execute_subprocess(
        self, script_path: Path, input_data: dict, limits: ResourceLimits
    ) -> ScriptResult:
        """Execute the script via subprocess with rlimit and input via stdin."""

        def set_limits():
            if platform.system() != "Windows" and resource is not None:
                try:
                    resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_sec, limits.cpu_sec))
                    resource.setrlimit(resource.RLIMIT_AS, (limits.mem_bytes, limits.mem_bytes))
                    resource.setrlimit(resource.RLIMIT_FSIZE, (limits.fsize_bytes, limits.fsize_bytes))
                    resource.setrlimit(resource.RLIMIT_NPROC, (limits.nproc, limits.nproc))
                except (ValueError, resource.error) as e:
                    logger.warning("rlimit_failed", extra={"error": str(e)})

        try:
            proc = subprocess.Popen(
                ["python", "-I", "-S", str(script_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                preexec_fn=set_limits if platform.system() != "Windows" else None,
                text=True,
            )

            stdin_data = json.dumps(input_data, ensure_ascii=False, default=str)
            try:
                stdout, stderr = proc.communicate(input=stdin_data, timeout=limits.cpu_sec)
            except subprocess.TimeoutExpired:
                proc.kill()
                stdout, stderr = proc.communicate()
                return ScriptResult(
                    status="timeout",
                    exit_code=-9,
                    stdout=stdout[:self.MAX_OUTPUT_BYTES] if stdout else "",
                    stderr=stderr[:self.MAX_OUTPUT_BYTES] if stderr else "",
                    error="Script execution timed out",
                    truncated=bool(stdout and len(stdout) > self.MAX_OUTPUT_BYTES),
                )

            # Extract RESULT from stdout
            output = stdout if stdout else ""
            truncated = len(output) > self.MAX_OUTPUT_BYTES
            output = output[:self.MAX_OUTPUT_BYTES]

            # Check if stdout starts with "RESULT: " pattern
            result_data = output
            for line in output.split("\n"):
                if line.startswith("RESULT:"):
                    result_data = line[len("RESULT:"):].strip()
                    break

            status = "success" if proc.returncode == 0 else "failed"
            return ScriptResult(
                status=status,
                exit_code=proc.returncode,
                stdout=result_data,
                stderr=(stderr or "")[:self.MAX_OUTPUT_BYTES],
                truncated=truncated,
            )

        except Exception as e:
            return ScriptResult(
                status="failed",
                exit_code=-1,
                error=str(e),
            )

    async def test(self, code: str, mock_input: dict = None) -> ScriptResult:
        """Test-run a script with mock input. Returns result."""
        input_data = mock_input or {"vars": {"test": True}, "node_outputs": {}}
        return await self.run(code, input_data)


# Singleton
sandbox_runner = ScriptRunner()
