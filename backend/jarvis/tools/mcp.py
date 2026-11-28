"""Minimal MCP stdio client (JSON-RPC 2.0, newline delimited).

Used by the API-Anything adapter. It is deliberately small and strict: every
request has a timeout, and an unexpected or malformed message is an error
rather than something to guess around.
"""

from __future__ import annotations

import json
import os
import selectors
import subprocess
import time
from dataclasses import dataclass
from typing import Any


class McpError(RuntimeError):
    pass


@dataclass
class McpTool:
    name: str
    description: str = ""
    input_schema: dict | None = None

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema or {}}


class McpStdioClient:
    def __init__(self, command: list[str], *, env: dict[str, str] | None = None, timeout: float = 20.0) -> None:
        self.command = command
        self.timeout = timeout
        self._env = {**os.environ, **(env or {})}
        self._proc: subprocess.Popen | None = None
        self._next_id = 0
        self._sel = selectors.DefaultSelector()
        self._buffer = b""
        self.server_info: dict = {}

    def __enter__(self) -> "McpStdioClient":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def start(self) -> None:
        self._proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=self._env,
        )
        assert self._proc.stdout is not None
        self._sel.register(self._proc.stdout, selectors.EVENT_READ)

    def close(self) -> None:
        if self._proc:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
            self._proc = None
        self._sel.close()
        self._sel = selectors.DefaultSelector()

    def _write(self, message: dict) -> None:
        if not self._proc or not self._proc.stdin:
            raise McpError("MCP process is not running")
        self._proc.stdin.write((json.dumps(message) + "\n").encode())
        self._proc.stdin.flush()

    def _read_message(self, deadline: float) -> dict:
        assert self._proc and self._proc.stdout
        while True:
            newline = self._buffer.find(b"\n")
            if newline >= 0:
                line, self._buffer = self._buffer[:newline], self._buffer[newline + 1 :]
                if line.strip():
                    try:
                        return json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise McpError(f"malformed MCP message: {exc}") from exc
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise McpError("MCP request timed out")
            events = self._sel.select(remaining)
            if not events:
                raise McpError("MCP request timed out")
            chunk = os.read(self._proc.stdout.fileno(), 65536)
            if not chunk:
                raise McpError("MCP server closed the stream")
            self._buffer += chunk

    def request(self, method: str, params: dict | None = None) -> Any:
        self._next_id += 1
        request_id = self._next_id
        self._write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
        deadline = time.monotonic() + self.timeout
        while True:
            message = self._read_message(deadline)
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise McpError(str(message["error"].get("message", message["error"])))
            return message.get("result")

    def notify(self, method: str, params: dict | None = None) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def initialize(self, client_name: str = "jarvis") -> dict:
        result = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": client_name, "version": "0.1.0"},
            },
        )
        self.server_info = result or {}
        self.notify("notifications/initialized")
        return self.server_info

    def list_tools(self) -> list[McpTool]:
        result = self.request("tools/list") or {}
        return [
            McpTool(t.get("name", ""), t.get("description", ""), t.get("inputSchema"))
            for t in result.get("tools", [])
            if t.get("name")
        ]

    def call_tool(self, name: str, arguments: dict) -> Any:
        return self.request("tools/call", {"name": name, "arguments": arguments})
