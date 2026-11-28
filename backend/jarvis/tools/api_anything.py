"""API-Anything adapter (MCP over stdio, or JSON-RPC over HTTP).

API-Anything exposes website operations. This adapter never assumes the whole
web is available: it asks the server what it has, registers those operations as
declared (not trusted) tools, and calls them through the registry policy.

The MCP tool names below are configurable because the upstream surface can
change; if a name is missing the adapter fails loudly instead of guessing.
"""

from __future__ import annotations

import json
import os
import shlex
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

from .mcp import McpError, McpStdioClient
from .registry import RegistrationResult, UnifiedToolRegistry
from .schema import CostInfo, CostTier, ToolDescriptor, Trust

DEFAULT_TOOL_MAP = {
    "list_sites": "list_sites",
    "search_operations": "search_operations",
    "list_operations": "list_operations",
    "get_schema": "get_operation_schema",
    "call": "call_operation",
    "batch": "batch_operations",
    "job_result": "get_job",
    "learn": "learn_site",
    "validate": "validate_operation",
}


class ApiAnythingUnavailable(RuntimeError):
    pass


def _unwrap(result: Any) -> Any:
    """MCP results arrive as content blocks; return the decoded payload."""
    if isinstance(result, dict) and "content" in result:
        texts = [c.get("text", "") for c in result["content"] if isinstance(c, dict)]
        joined = "\n".join(t for t in texts if t)
        try:
            return json.loads(joined)
        except json.JSONDecodeError:
            return {"text": joined}
    return result


@dataclass
class ApiAnythingAdapter:
    command: list[str] | None = None
    http_url: str | None = None
    tool_map: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TOOL_MAP))
    timeout: float = 25.0
    _tool_names: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.command is None:
            raw = os.environ.get("JARVIS_API_ANYTHING_CMD", "").strip()
            self.command = shlex.split(raw) if raw else None
        if self.http_url is None:
            self.http_url = os.environ.get("JARVIS_API_ANYTHING_URL") or None

    # ------------------------------------------------------------ availability
    def available(self) -> tuple[bool, str]:
        if self.http_url:
            return True, f"http endpoint {self.http_url}"
        if not self.command:
            return False, (
                "API-Anything is not configured. Set JARVIS_API_ANYTHING_CMD to its MCP command "
                "(or JARVIS_API_ANYTHING_URL for its HTTP endpoint)."
            )
        import shutil

        if not shutil.which(self.command[0]):
            return False, f"MCP command not found: {self.command[0]}"
        return True, "stdio MCP command configured"

    # ------------------------------------------------------------------ session
    @contextmanager
    def _session(self) -> Iterator[McpStdioClient]:
        if not self.command:
            raise ApiAnythingUnavailable(self.available()[1])
        with McpStdioClient(self.command, timeout=self.timeout) as client:
            client.initialize("jarvis-api-anything")
            self._tool_names = {t.name for t in client.list_tools()}
            yield client

    def _resolve(self, logical: str) -> str:
        name = self.tool_map.get(logical, logical)
        if self._tool_names and name not in self._tool_names:
            raise McpError(
                f"API-Anything server has no tool '{name}' for '{logical}'. "
                f"Available: {sorted(self._tool_names)}"
            )
        return name

    def _http(self, method: str, params: dict) -> Any:
        assert self.http_url
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        req = urllib.request.Request(
            self.http_url, data=body, headers={"Content-Type": "application/json", "Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            payload = json.loads(resp.read().decode())
        if "error" in payload:
            raise McpError(str(payload["error"]))
        return payload.get("result")

    # ------------------------------------------------------------- operations
    def list_sites(self) -> Any:
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("list_sites"), "arguments": {}}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("list_sites"), {}))

    def search_operations(self, query: str) -> Any:
        args = {"query": query}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("search_operations"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("search_operations"), args))

    def list_operations(self, site: str) -> Any:
        args = {"site": site}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("list_operations"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("list_operations"), args))

    def get_schema(self, operation: str) -> Any:
        args = {"operation": operation}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("get_schema"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("get_schema"), args))

    def call(self, operation: str, params: dict) -> Any:
        args = {"operation": operation, "params": params}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("call"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("call"), args))

    def batch(self, calls: list[dict]) -> Any:
        args = {"calls": calls}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("batch"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("batch"), args))

    def job_result(self, job_id: str) -> Any:
        args = {"job_id": job_id}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("job_result"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("job_result"), args))

    def learn(self, url: str) -> Any:
        args = {"url": url}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("learn"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("learn"), args))

    def validate(self, operation: str) -> Any:
        args = {"operation": operation}
        if self.http_url:
            return _unwrap(self._http("tools/call", {"name": self._resolve("validate"), "arguments": args}))
        with self._session() as client:
            return _unwrap(client.call_tool(self._resolve("validate"), args))

    # --------------------------------------------------------------- registry
    def register_into(
        self,
        registry: UnifiedToolRegistry,
        *,
        site: str | None = None,
        query: str | None = None,
        operations: list[dict] | None = None,
    ) -> list[RegistrationResult]:
        ops = operations
        if ops is None:
            raw = self.list_operations(site) if site else self.search_operations(query or "")
            ops = raw.get("operations", raw) if isinstance(raw, dict) else raw
        results: list[RegistrationResult] = []
        for op in ops or []:
            if not isinstance(op, dict):
                continue
            name = op.get("id") or op.get("name") or op.get("operation")
            if not name:
                continue
            auth = op.get("auth") or op.get("authentication") or "site_session"
            permissions = tuple(op.get("permissions") or ("network.read",))
            descriptor = ToolDescriptor(
                provider="api-anything",
                name=str(name),
                description=str(op.get("description") or f"{site or 'site'} operation {name}"),
                input_schema=op.get("input_schema") or op.get("params") or {},
                output_schema=op.get("output_schema") or {},
                auth=str(auth),
                permissions=permissions,
                cost=CostInfo(CostTier.FREE, note="free cloud quota, if any, is governed by the site"),
                rate_limit=op.get("rate_limit"),
                trust=Trust.DECLARED,
                source="api-anything",
                last_validated=op.get("validated_at"),
                tags=tuple(op.get("tags") or ("web", "api-anything")),
            )
            results.append(registry.register(descriptor))
        return results
