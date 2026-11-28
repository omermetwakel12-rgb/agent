"""Command line entry points: inspect, plan, speak, benchmark, demo, serve."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .core.graph import PHI, Graph
from .core.nexus import NexusCore
from .storage.persistent_memory import PersistentMemory
from .emotions.context import ConversationContext
from .emotions.engine import EmotionalExpressionEngine
from .emotions.model import EmotionState
from .emotions.taxonomy import Emotion
from .memory.store import MemoryStore
from .state.machine import STATES, OperationalState, StateMachine, StateStore
from .state.updates import SpokenStatusPolicy
from .tools.builtin import register_builtins
from .tools.registry import UnifiedToolRegistry
from .providers.registry import ProviderRegistry
from .voice.bench import run as run_bench
from .voice.engines.catalog import describe_all
from .voice.languages import PROFILES, detect_language
from .voice.router import NoEngineAvailable, VoiceRouter


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def cmd_engines(_args) -> int:
    for engine in describe_all():
        print(
            f"{engine['name']:<14} cost={engine['cost']:<10} license={engine['license'][:28]:<28} "
            f"emotion={engine['emotion_control']:<14} langs={','.join(engine['languages'])[:60]} verified={engine['verified']}"
        )
    return 0


def cmd_states(_args) -> int:
    for state, definition in STATES.items():
        print(f"{state.value:<18} spoken={definition.spoken_policy.value:<9} tone={definition.tone.value:<12} orb={definition.orb.motion}")
    return 0


def cmd_plan(args) -> int:
    language = args.language or detect_language(args.text)
    context = ConversationContext.from_text(args.text, language=language)
    engine = EmotionalExpressionEngine()
    decision = engine.decide(context, operational_state=args.operational_state)
    router = VoiceRouter()
    try:
        instruction = router.route(
            args.text,
            decision.state,
            language=language,
            accent=args.accent,
            dialect=args.dialect,
            require_available=args.require_engine,
        )
    except NoEngineAvailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _print({"decision": decision.state.to_dict(), "instruction": instruction.to_dict()})
    return 0


def cmd_speak(args) -> int:
    language = args.language or detect_language(args.text)
    router = VoiceRouter()
    state = EmotionState(emotion=Emotion(args.emotion), intensity=args.intensity, language=language)
    try:
        instruction = router.route(args.text, state, language=language, accent=args.accent, dialect=args.dialect)
    except NoEngineAvailable as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    engine = router.engines[instruction.engine]
    result = engine.synthesize(instruction, out / f"{instruction.engine}-{language}.wav")
    _print(
        {
            "engine": result.engine,
            "ok": result.ok,
            "path": str(result.path) if result.path else None,
            "duration_s": round(result.duration_s, 2),
            "latency_s": round(result.latency_s, 2),
            "applied": result.applied,
            "limitations": result.limitations,
            "error": result.error,
        }
    )
    return 0 if result.ok else 1


def cmd_bench(args) -> int:
    subset = None
    if getattr(args, "engines", None):
        from .voice.engines.catalog import ENGINES

        unknown = [n for n in args.engines if n not in ENGINES]
        if unknown:
            raise SystemExit(f"unknown engines: {unknown}; known: {sorted(ENGINES)}")
        subset = {n: ENGINES[n] for n in args.engines}
    report = run_bench(Path(args.out), engines=subset, languages=tuple(args.languages))
    print((Path(args.out) / "report.md").read_text(encoding="utf-8"))
    _print({"summary": report["summary"], "skipped": report["skipped"]})
    return 0


def cmd_providers(args) -> int:
    registry = ProviderRegistry()
    if args.validate:
        result = registry.validate(args.validate)
        body = result.get("body")
        _print({**{k: v for k, v in result.items() if k != "body"}, "body_preview": str(body)[:200] if body else ""})
        return 0 if result.get("ok") else 1
    report = registry.to_dict()
    if args.query:
        report["apis"] = {api.name: api.__dict__ for api in registry.search_apis(args.query)}
    report["providers"] = {
        name: info for name, info in report["providers"].items() if not args.free_only or info["cost"] != "paid"
    }
    _print(report)
    return 0


def cmd_tools(args) -> int:
    registry = UnifiedToolRegistry()
    memory = MemoryStore(":memory:")
    register_builtins(registry, memory)
    if args.query:
        _print(registry.search(args.query, limit=args.limit))
    else:
        _print({"stats": registry.stats(), "index": registry.index()})
    return 0


def cmd_demo(args) -> int:
    """Walk the reference Arabic request through the real pipeline."""
    request = args.text
    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    machine = StateMachine(StateStore(data_dir / "state.db"))
    memory = MemoryStore(data_dir / "memory.db")
    registry = UnifiedToolRegistry()
    register_builtins(registry, memory)
    emotions = EmotionalExpressionEngine()
    spoken = SpokenStatusPolicy(min_gap_s=0.0, max_per_minute=100)
    router = VoiceRouter()

    memory.remember("The user prefers concise answers and Arabic by default.", kind="preference", tags=("user", "language"))
    memory.remember("The user is building a JARVIS-style assistant on Android.", kind="fact", tags=("project", "jarvis"))

    language = detect_language(request)
    transcript: list[dict] = []
    machine.subscribe(lambda ev: transcript.append(ev.to_dict()))

    def step(state: OperationalState, payload: dict, reason: str) -> None:
        ev = machine.transition(state, reason=reason, payload=payload)
        update = spoken.on_event(ev, language=language)
        print(f"[{state.value:<16}] {reason}")
        if update and update.should_speak:
            print(f"   speaks({update.language}): {update.text}")

    step(OperationalState.WAKE_DETECTED, {}, "wake phrase matched")
    step(OperationalState.LISTENING, {}, "capture started")
    step(OperationalState.UNDERSTANDING, {"transcript": request}, "speech ended")
    recalled = memory.recall("jarvis android project user language preferences", limit=3)
    print(f"   memory: {len(recalled)} relevant items recalled")
    step(OperationalState.THINKING, {}, "intent resolved")
    step(OperationalState.PLANNING, {"steps": "البحث، المقارنة، إنشاء المشروع، الخطة التسويقية"}, "complex request recognised")
    step(OperationalState.RESEARCHING, {"source_count": 6}, "research tool invoked")
    found = registry.search("open source ai tools compare research", limit=3)
    print(f"   tools: {[t['key'] for t in found]}")
    step(OperationalState.EXECUTING, {"step": "إنشاء ملفات المشروع"}, "tool call started")
    step(OperationalState.VERIFYING, {}, "tool call finished")
    if args.fail:
        step(OperationalState.ERROR, {"error": "the scaffold step failed"}, "verification failed")
        step(OperationalState.RECOVERING, {}, "error handled")
        step(OperationalState.COMPLETED, {"verdict": "failed", "error": "scaffold step failed"}, "turn ended")
    else:
        step(OperationalState.COMPLETED, {"result": "أنشأت المشروع، وقارنت الأدوات، وكتبت الخطة التسويقية."}, "verification passed")

    context = ConversationContext.from_text("شكراً، هذا ممتاز", language="ar", turn_index=1)
    decision = emotions.decide(context, operational_state=machine.state.value)
    answer = "تم كل شيء. أنشأت لك المشروع، وقارنت الأدوات، وكتبت الخطة التسويقية."
    instruction = router.route(answer, decision.state, language="ar", require_available=False)
    print(f"   final emotion: {decision.state.emotion.value} ({decision.state.intensity})")
    print(f"   voice engine: {instruction.engine}, limitations: {instruction.limitations}")
    if args.speak:
        engine = router.engines[instruction.engine]
        result = engine.synthesize(instruction, data_dir / "demo-ar.wav")
        print(f"   audio: ok={result.ok} path={result.path} duration={result.duration_s:.2f}s")
    _print({"events": len(transcript), "memory_items": memory.count(), "final_state": machine.state.value})
    return 0


def _durable(args) -> PersistentMemory:
    data_dir = Path(getattr(args, "data_dir", None) or os.environ.get("JARVIS_DATA_DIR", ".jarvis"))
    return PersistentMemory(data_dir / "persistent-memory.json")


def cmd_graph(args) -> int:
    durable = _durable(args)
    if args.graph_command == "index":
        graph = Graph(durable.namespace)
        report = graph.index_codebase(str(Path(args.root)), include_tests=not args.no_tests)
        durable.save_graph(graph)
        merged = {"saved": True, "path": str(durable.path)}
        _print({"index": report, **merged})
        return 0
    if args.graph_command == "stats":
        _print(durable.load_graph().stats())
        return 0
    graph = durable.load_graph()
    if not len(graph):
        print("graph is empty; run `jarvis graph index --root <dir>` first", file=sys.stderr)
        return 2
    origin = args.origin
    if not graph.has_node(origin):
        matches = [n.id for n in graph.nodes() if origin.lower() in n.id.lower()][:10]
        _print({"error": f"unknown node '{origin}'", "did_you_mean": matches})
        return 2
    ranked = graph.relevance(origin, max_depth=args.depth, limit=args.limit)
    _print(
        {
            "origin": origin,
            "phi": round(PHI, 6),
            "depth": args.depth,
            "results": [{"node": node_id, "score": score} for node_id, score in ranked],
            "stats": {"nodes": len(graph), "edges": len(graph.edges())},
        }
    )
    return 0


def cmd_memory(args) -> int:
    durable = _durable(args)
    if args.memory_command == "add":
        record = durable.remember(
            args.text,
            kind=args.kind,
            tags=tuple(args.tags or ()),
            importance=args.importance,
        )
        durable.flush()
        _print(record.to_dict() | {"preview": record.preview})
        return 0
    if args.memory_command == "search":
        hits = durable.recall(args.query, limit=args.limit)
        durable.flush()
        _print(
            {
                "query": args.query,
                "count": len(hits),
                "memories": [
                    {
                        "checksum": record.checksum,
                        "kind": record.kind,
                        "preview": record.preview,
                        "importance": record.importance,
                        "phi_weight": round(record.phi_weight(), 6),
                        "tags": list(record.tags),
                    }
                    for record in hits
                ],
            }
        )
        return 0
    if args.memory_command == "sync":
        report = durable.sync(push=not args.no_push, pull=not args.no_pull)
        _print(report)
        return 0 if report.get("connected") or report.get("errors") else 0
    _print(durable.stats())
    return 0


def cmd_run(args) -> int:
    durable = _durable(args)
    registry = UnifiedToolRegistry()
    register_builtins(registry, durable)
    core = NexusCore(
        memory=durable,
        workspace=args.workspace,
        graph=durable.load_graph(),
        tools=registry,
        index_root=args.index_root,
        allow_paid=args.allow_paid,
        granted_permissions=tuple(args.grant or ("fs.read", "fs.write")),
    )
    result = core.run(
        args.instruction,
        locale=args.locale,
        max_steps=args.max_steps,
        approve_dangerous=args.approve_dangerous,
    )
    _print(result.to_dict())
    return 0 if result.status == "completed" else 1


def cmd_serve(args) -> int:
    try:
        import uvicorn
    except ImportError:
        print("uvicorn is required: pip install 'jarvis-core[server]'", file=sys.stderr)
        return 2
    from .api.server import create_app

    uvicorn.run(create_app(data_dir=args.data_dir), host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jarvis", description=f"JARVIS core {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("engines", help="capability matrix of voice engines").set_defaults(func=cmd_engines)
    sub.add_parser("states", help="operational states and their policies").set_defaults(func=cmd_states)

    plan = sub.add_parser("plan", help="emotion decision + voice instruction for a text")
    plan.add_argument("text")
    plan.add_argument("--language")
    plan.add_argument("--accent")
    plan.add_argument("--dialect")
    plan.add_argument("--operational-state", dest="operational_state")
    plan.add_argument("--require-engine", action="store_true")
    plan.set_defaults(func=cmd_plan)

    speak = sub.add_parser("speak", help="synthesise with the best installed engine")
    speak.add_argument("text")
    speak.add_argument("--language")
    speak.add_argument("--accent")
    speak.add_argument("--dialect")
    speak.add_argument("--emotion", default="warm")
    speak.add_argument("--intensity", type=float, default=0.5)
    speak.add_argument("--out", default="out")
    speak.set_defaults(func=cmd_speak)

    providers = sub.add_parser("providers", help="model providers and free public APIs")
    providers.add_argument("--query", default=None, help="filter free APIs")
    providers.add_argument("--free-only", action="store_true", help="hide paid model providers")
    providers.add_argument("--validate", default=None, metavar="API", help="call one free API to prove it works")
    providers.set_defaults(func=cmd_providers)

    bench = sub.add_parser("bench", help="measure installed engines")
    bench.add_argument("--out", default="bench-out")
    bench.add_argument("--languages", nargs="*", default=["ar", "en-GB", "en-US"])
    bench.add_argument("--engines", nargs="*", default=None, help="restrict to these engine names")
    bench.set_defaults(func=cmd_bench)

    tools = sub.add_parser("tools", help="unified tool registry")
    tools.add_argument("--query")
    tools.add_argument("--limit", type=int, default=8)
    tools.set_defaults(func=cmd_tools)

    demo = sub.add_parser("demo", help="reference Arabic end-to-end run")
    demo.add_argument("--text", default="Hey Jarvis, ابحث عن أفضل أدوات الذكاء الاصطناعي المفتوحة، وقارنها، ثم أنشئ لي مشروعاً أولياً بواجهة احترافية، واكتب خطة تسويقية له.")
    demo.add_argument("--data-dir", default=".jarvis-demo")
    demo.add_argument("--fail", action="store_true", help="exercise the failure path")
    demo.add_argument("--speak", action="store_true")
    demo.set_defaults(func=cmd_demo)

    graph = sub.add_parser("graph", help="knowledge graph: index the codebase, query neighbours, show stats")
    graph.add_argument("--data-dir", default=None, help="where the graph snapshot lives")
    gsub = graph.add_subparsers(dest="graph_command", required=True)
    gindex = gsub.add_parser("index", help="scan a Python tree into the graph")
    gindex.add_argument("--root", default=".")
    gindex.add_argument("--no-tests", action="store_true", help="skip test modules")
    gindex.set_defaults(graph_command="index")
    gquery = gsub.add_parser("query", help="rank nodes by golden-ratio proximity")
    gquery.add_argument("origin", help="node id, e.g. mod:jarvis.core.graph")
    gquery.add_argument("--depth", type=int, default=3)
    gquery.add_argument("--limit", type=int, default=10)
    gquery.set_defaults(graph_command="query")
    gstats = gsub.add_parser("stats", help="node/edge counts and fingerprint")
    gstats.set_defaults(graph_command="stats")
    graph.set_defaults(func=cmd_graph)

    memory = sub.add_parser("memory", help="durable memory: add, search, sync with Supabase, stats")
    memory.add_argument("--data-dir", default=None)
    msub = memory.add_subparsers(dest="memory_command", required=True)
    madd = msub.add_parser("add", help="store a memory")
    madd.add_argument("text")
    madd.add_argument("--kind", default="note")
    madd.add_argument("--tags", nargs="*", default=None)
    madd.add_argument("--importance", type=float, default=0.5)
    madd.set_defaults(memory_command="add")
    msearch = msub.add_parser("search", help="recall with phi decay")
    msearch.add_argument("query")
    msearch.add_argument("--limit", type=int, default=5)
    msearch.set_defaults(memory_command="search")
    msync = msub.add_parser("sync", help="push/pull with Supabase (no-op when unconfigured)")
    msync.add_argument("--no-push", action="store_true")
    msync.add_argument("--no-pull", action="store_true")
    msync.set_defaults(memory_command="sync")
    mstats = msub.add_parser("stats", help="local and remote state")
    mstats.set_defaults(memory_command="stats")
    memory.set_defaults(func=cmd_memory)

    run = sub.add_parser("run", help="execute one instruction through nexus: plan, council, execute, verify")
    run.add_argument("instruction", help="the task, in Arabic or English")
    run.add_argument("--locale", choices=("ar", "en"), default=None)
    run.add_argument("--max-steps", type=int, default=None)
    run.add_argument("--workspace", default=os.environ.get("JARVIS_WORKSPACE", "workspace"))
    run.add_argument("--index-root", default=os.environ.get("JARVIS_INDEX_ROOT") or None)
    run.add_argument("--data-dir", default=os.environ.get("JARVIS_DATA_DIR", ".jarvis"))
    run.add_argument("--grant", action="append", metavar="PERMISSION", default=None,
                     help="permission to grant, repeatable (default: fs.read, fs.write)")
    run.add_argument("--approve-dangerous", action="store_true",
                     help="allow steps whose effects leave the workspace jail")
    run.add_argument("--allow-paid", action="store_true", help="allow paid tool tiers")
    run.set_defaults(func=cmd_run)

    serve = sub.add_parser("serve", help="run the HTTP/SSE server")
    serve.add_argument("--host", default=os.environ.get("JARVIS_HOST", "127.0.0.1"))
    serve.add_argument("--port", type=int, default=int(os.environ.get("JARVIS_PORT", "8765")))
    serve.add_argument("--data-dir", default=".jarvis")
    serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
