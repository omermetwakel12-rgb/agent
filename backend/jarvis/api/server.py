"""HTTP surface for the Android client and the CLI.

The state machine is the source of truth. The phone subscribes to ``/events``
(SSE) and reconnects with ``Last-Event-ID``; it never invents state locally.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..core.graph import PHI, Graph
from ..emotions.context import ConversationContext
from ..emotions.engine import EmotionalExpressionEngine
from ..emotions.model import EmotionState
from ..emotions.taxonomy import DeliveryStyle, Emotion
from ..memory.store import MemoryStore
from ..storage.persistent_memory import PersistentMemory
from ..state.machine import STATES, OperationalState, StateMachine, StateStore, StateTransitionError
from ..state.updates import SpokenStatusPolicy
from ..tools.builtin import register_builtins
from ..tools.registry import UnifiedToolRegistry
from ..voice.engines.catalog import describe_all, installed
from ..voice.languages import PROFILES, detect_language
from ..providers.registry import ProviderRegistry
from ..voice.router import NoEngineAvailable, VoiceRouter


class TransitionBody(BaseModel):
    state: str
    reason: str = ""
    payload: dict = Field(default_factory=dict)


class VoicePlanBody(BaseModel):
    text: str
    language: str | None = None
    accent: str | None = None
    dialect: str | None = None
    operational_state: str | None = None
    emotion: str | None = None
    intensity: float | None = None
    style: str | None = None
    turn_index: int = 0


class MemoryBody(BaseModel):
    text: str
    kind: str = "note"
    tags: list[str] = Field(default_factory=list)
    importance: float = 0.5


class GraphIndexBody(BaseModel):
    root: str = "."
    include_tests: bool = True


class GraphQueryBody(BaseModel):
    origin: str
    depth: int = 3
    limit: int = 10


class SyncBody(BaseModel):
    push: bool = True
    pull: bool = True
    limit: int = 200


def _resolve_graph_root(raw: str) -> Path:
    """Keep indexing inside an explicit allowlist when the operator set one."""
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    resolved = candidate.resolve()
    if not resolved.is_dir():
        raise HTTPException(400, f"not a directory: {raw}")
    allowed = os.environ.get("JARVIS_GRAPH_ALLOWED_ROOT")
    if allowed:
        root_allowed = Path(allowed).expanduser().resolve()
        if resolved != root_allowed and root_allowed not in resolved.parents:
            raise HTTPException(403, "path is outside JARVIS_GRAPH_ALLOWED_ROOT")
    return resolved


def create_app(
    *,
    data_dir: str | Path | None = None,
    machine: StateMachine | None = None,
    memory: MemoryStore | None = None,
    registry: UnifiedToolRegistry | None = None,
    router: VoiceRouter | None = None,
    providers: ProviderRegistry | None = None,
) -> FastAPI:
    root = Path(data_dir or os.environ.get("JARVIS_DATA_DIR", ".jarvis"))
    root.mkdir(parents=True, exist_ok=True)

    machine = machine or StateMachine(StateStore(root / "state.db"))
    memory = memory or MemoryStore(root / "memory.db")
    registry = registry or UnifiedToolRegistry()
    if not registry.all():
        register_builtins(registry, memory)
    durable = PersistentMemory(root / "persistent-memory.json")
    router = router or VoiceRouter()
    providers = providers or ProviderRegistry()
    emotions = EmotionalExpressionEngine()
    spoken = SpokenStatusPolicy()

    app = FastAPI(title="JARVIS core", version=__version__)
    app.state.machine = machine
    app.state.memory = memory
    app.state.registry = registry
    app.state.router = router
    app.state.providers = providers
    app.state.emotions = emotions
    app.state.durable = durable
    app.state.spoken = spoken

    @app.get("/health")
    def health() -> dict:
        return {
            "ok": True,
            "version": __version__,
            "state": machine.state.value,
            "engines_installed": installed(),
            "memory_items": memory.count(),
            "tools": len(registry.all()),
        }

    @app.get("/state")
    def state() -> dict:
        return {"state": machine.state.value, "definition": machine.definition().to_dict(), "orb": machine.orb()}

    @app.get("/states")
    def states() -> dict:
        return {s.value: d.to_dict() for s, d in STATES.items()}

    @app.get("/orb")
    def orb() -> dict:
        return machine.orb()

    @app.post("/state/transition")
    def transition(body: TransitionBody) -> dict:
        try:
            target = OperationalState(body.state)
        except ValueError:
            raise HTTPException(400, f"unknown state '{body.state}'")
        try:
            event = machine.transition(target, reason=body.reason, payload=body.payload)
        except StateTransitionError as exc:
            raise HTTPException(409, str(exc))
        update = spoken.on_event(event)
        return {"event": event.to_dict(), "spoken": update.to_dict() if update else None}

    @app.get("/events")
    async def events(
        request: Request,
        last_event_id: int = Query(0, alias="last_event_id"),
        once: bool = False,
    ) -> StreamingResponse:
        header = request.headers.get("last-event-id")
        cursor = int(header) if header and header.isdigit() else last_event_id

        async def stream():
            nonlocal cursor
            yield f"event: snapshot\ndata: {json.dumps({'state': machine.state.value, 'orb': machine.orb()})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                for ev in machine.replay(cursor, limit=100):
                    cursor = ev.id
                    yield f"id: {ev.id}\nevent: state\ndata: {json.dumps(ev.to_dict(), ensure_ascii=False)}\n\n"
                if once:
                    break
                await asyncio.sleep(0.5)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/voice/plan")
    def voice_plan(body: VoicePlanBody) -> dict:
        language = body.language or detect_language(body.text)
        context = ConversationContext.from_text(body.text, language=language, turn_index=body.turn_index)
        decision = emotions.decide(context, operational_state=body.operational_state)
        emotion_state = decision.state
        if body.emotion:
            emotion_state = EmotionState(
                emotion=Emotion(body.emotion),
                intensity=body.intensity if body.intensity is not None else emotion_state.intensity,
                style=DeliveryStyle(body.style) if body.style else emotion_state.style,
                behaviors=emotion_state.behaviors,
                language=language,
            )
        try:
            instruction = router.route(
                body.text,
                emotion_state,
                language=language,
                accent=body.accent,
                dialect=body.dialect,
                require_available=False,
            )
        except NoEngineAvailable as exc:
            raise HTTPException(503, str(exc))
        return {
            "detected_language": language,
            "decision": {
                "emotion": decision.state.to_dict(),
                "style": decision.style.value,
                "behaviors": [b.value for b in decision.behaviors],
                "rationale": decision.rationale,
            },
            "instruction": instruction.to_dict(),
            "profiles": {k: {"display_name": p.display_name, "bcp47": p.bcp47, "rtl": p.rtl} for k, p in PROFILES.items()},
        }

    @app.get("/voice/engines")
    def voice_engines() -> list[dict]:
        return describe_all()

    @app.get("/tools")
    def tools_index() -> list[dict]:
        return registry.index()

    @app.get("/tools/search")
    def tools_search(q: str = Query(..., min_length=1), limit: int = 8) -> list[dict]:
        return registry.search(q, limit=limit)

    @app.get("/tools/{provider}/{name}")
    def tool_detail(provider: str, name: str) -> dict:
        detail = registry.describe(f"{provider}:{name}")
        if not detail:
            raise HTTPException(404, "unknown tool")
        return detail

    @app.get("/tools/analytics")
    def tools_analytics() -> dict:
        return {"stats": registry.stats(), "usage": registry.analytics()}

    @app.get("/providers")
    def providers_index() -> dict:
        return providers.to_dict()

    @app.get("/providers/{name}")
    def provider_detail(name: str) -> dict:
        for spec_name, spec in providers.model_providers.items():
            if spec_name == name:
                ok, why = providers.configured(name)
                return {
                    "name": name,
                    "kind": spec.kind,
                    "cost": spec.cost.value,
                    "free_tier": spec.free_tier,
                    "configured": ok,
                    "why": why,
                    "models": [m.id for m in providers.models_for(name)],
                }
        for api in providers.apis.values():
            if api.name == name:
                return {
                    "name": api.name,
                    "title": api.title,
                    "verified": api.verified,
                    "verified_note": api.verified_note,
                    "params": api.params,
                    "url_template": api.url_template,
                }
        raise HTTPException(404, "unknown provider")


    @app.get("/storage")
    def storage_stats() -> dict:
        return durable.stats()

    @app.post("/storage/sync")
    def storage_sync(body: SyncBody | None = None) -> dict:
        options = body or SyncBody()
        return durable.sync(push=options.push, pull=options.pull, limit=options.limit)

    @app.get("/graph")
    def graph_stats() -> dict:
        graph = durable.load_graph()
        stats = graph.stats()
        stats["phi"] = round(PHI, 6)
        stats["stored_at"] = str(durable.path)
        return stats

    @app.post("/graph/index")
    def graph_index(body: GraphIndexBody) -> dict:
        target = _resolve_graph_root(body.root)
        graph = Graph(durable.namespace)
        report = graph.index_codebase(str(target), include_tests=body.include_tests)
        durable.save_graph(graph)
        return {"index": report, "nodes": len(graph), "edges": len(graph.edges())}

    @app.post("/graph/query")
    def graph_query(body: GraphQueryBody) -> dict:
        graph = durable.load_graph()
        if not graph.has_node(body.origin):
            raise HTTPException(404, f"unknown node '{body.origin}'")
        depth = max(1, min(body.depth, 4))
        limit = max(1, min(body.limit, 100))
        ranked = graph.relevance(body.origin, max_depth=depth, limit=limit)
        return {
            "origin": body.origin,
            "phi": round(PHI, 6),
            "depth": depth,
            "results": [{"node": node, "score": score} for node, score in ranked],
        }

    @app.get("/memory")
    def memory_recall(q: str = Query(..., min_length=1), limit: int = 5) -> dict:
        return {"memories": [m.to_dict() for m in memory.recall(q, limit=limit)]}

    @app.post("/memory")
    def memory_remember(body: MemoryBody) -> dict:
        return memory.remember(body.text, kind=body.kind, tags=tuple(body.tags), importance=body.importance).to_dict()

    return app


app = None
