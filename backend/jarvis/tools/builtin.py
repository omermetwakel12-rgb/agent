"""Built-in capabilities registered into the unified registry.

These describe what JARVIS already has (OpenHands tools, browser, Android
device control, files, coding, research, skills, memory) so one search surface
can find everything. Handlers are wired only where an implementation exists in
this repository; the rest are declared with an explicit trust level.
"""

from __future__ import annotations

from ..memory.store import MemoryStore
from .registry import UnifiedToolRegistry
from .schema import CostInfo, CostTier, ToolDescriptor, Trust


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


def _str(desc: str) -> dict:
    return {"type": "string", "description": desc}


def register_builtins(registry: UnifiedToolRegistry, memory: MemoryStore | None = None) -> list[str]:
    tools: list[ToolDescriptor] = [
        ToolDescriptor(
            provider="openhands",
            name="run_task",
            description="Delegate a software task to the OpenHands agent runtime.",
            input_schema=_obj({"task": _str("What to accomplish")}, ["task"]),
            output_schema=_obj({"result": _str("Summary")}),
            auth="local",
            permissions=("process.exec",),
            cost=CostInfo(CostTier.FREE, note="local runtime"),
            trust=Trust.VERIFIED,
            source="openhands",
            tags=("agent", "coding", "delegate"),
        ),
        ToolDescriptor(
            provider="browser",
            name="open_page",
            description="Open a URL in the on-device browser and read the page.",
            input_schema=_obj({"url": _str("URL to open")}, ["url"]),
            auth="none",
            permissions=("network.read",),
            cost=CostInfo(CostTier.FREE),
            trust=Trust.VERIFIED,
            source="app/browser",
            tags=("web", "research", "read"),
        ),
        ToolDescriptor(
            provider="browser",
            name="search_web",
            description="Search the web and return ranked results.",
            input_schema=_obj({"query": _str("Search query")}, ["query"]),
            auth="none",
            permissions=("network.read",),
            cost=CostInfo(CostTier.FREE),
            trust=Trust.VERIFIED,
            source="app/browser",
            tags=("web", "research", "search"),
        ),
        ToolDescriptor(
            provider="android",
            name="device_action",
            description="Perform a controlled action on the phone (open app, share, notify).",
            input_schema=_obj({"action": _str("Action name"), "target": _str("App or target")}, ["action"]),
            auth="local",
            permissions=("device.control",),
            cost=CostInfo(CostTier.FREE),
            trust=Trust.VERIFIED,
            source="app/system",
            tags=("android", "device", "phone"),
        ),
        ToolDescriptor(
            provider="files",
            name="read_file",
            description="Read a text file from the agent workspace.",
            input_schema=_obj({"path": _str("Path inside the workspace")}, ["path"]),
            auth="none",
            permissions=("fs.read",),
            cost=CostInfo(CostTier.FREE),
            trust=Trust.VERIFIED,
            source="backend",
            tags=("files", "read"),
        ),
        ToolDescriptor(
            provider="files",
            name="write_file",
            description="Write a text file inside the agent workspace.",
            input_schema=_obj({"path": _str("Path"), "content": _str("Contents")}, ["path", "content"]),
            auth="none",
            permissions=("fs.write",),
            cost=CostInfo(CostTier.FREE),
            trust=Trust.VERIFIED,
            source="backend",
            tags=("files", "write"),
        ),
        ToolDescriptor(
            provider="skills",
            name="load_skill",
            description="Load a skill's instructions into the current context.",
            input_schema=_obj({"name": _str("Skill name")}, ["name"]),
            auth="none",
            permissions=("fs.read",),
            cost=CostInfo(CostTier.FREE),
            trust=Trust.VERIFIED,
            source="skills",
            tags=("skills", "instructions"),
        ),
        ToolDescriptor(
            provider="research",
            name="compare_sources",
            description="Compare findings across sources and report agreement and conflicts.",
            input_schema=_obj({"topic": _str("Topic"), "sources": {"type": "array"}}, ["topic"]),
            auth="none",
            permissions=("network.read",),
            cost=CostInfo(CostTier.FREE),
            trust=Trust.DECLARED,
            source="backend",
            tags=("research", "compare", "analysis"),
        ),
        # Present so the cost policy is exercised: this one is blocked by default.
        ToolDescriptor(
            provider="premium-tts",
            name="cloud_voice",
            description="High-end hosted voice synthesis with a paid plan.",
            input_schema=_obj({"text": _str("Text")}, ["text"]),
            auth="api_key",
            permissions=("network.write",),
            cost=CostInfo(CostTier.PAID, quota="metered", note="per-character billing"),
            trust=Trust.DECLARED,
            source="example",
            tags=("voice", "tts", "paid"),
        ),
    ]

    if memory is not None:
        tools += [
            ToolDescriptor(
                provider="memory",
                name="remember",
                description="Store a durable fact about the user or a project.",
                input_schema=_obj(
                    {"text": _str("What to remember"), "kind": _str("note|fact|preference"), "tags": {"type": "array"}},
                    ["text"],
                ),
                output_schema=_obj({"id": {"type": "integer"}}),
                auth="none",
                permissions=("fs.write",),
                cost=CostInfo(CostTier.FREE),
                trust=Trust.VERIFIED,
                source="backend/memory",
                tags=("memory", "remember", "durable"),
                handler=lambda text, kind="note", tags=(): memory.remember(text, kind=kind, tags=tuple(tags)).to_dict(),
            ),
            ToolDescriptor(
                provider="memory",
                name="recall",
                description="Retrieve durable memories relevant to a query.",
                input_schema=_obj({"query": _str("What to look for"), "limit": {"type": "integer"}}, ["query"]),
                output_schema=_obj({"memories": {"type": "array"}}),
                auth="none",
                permissions=("fs.read",),
                cost=CostInfo(CostTier.FREE),
                trust=Trust.VERIFIED,
                source="backend/memory",
                tags=("memory", "recall", "search"),
                handler=lambda query, limit=5: [m.to_dict() for m in memory.recall(query, limit=int(limit))],
            ),
        ]

    return [registry.register(t).status for t in tools]
