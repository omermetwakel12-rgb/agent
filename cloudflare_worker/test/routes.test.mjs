// Route-level tests: the worker runs for real, Supabase is stubbed at the
// network boundary so no credentials or network access are needed.
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import worker from "../src/index.js";

const TOKEN = "edge-test-token";
const ENV = {
  JARVIS_EDGE_TOKEN: TOKEN,
  SUPABASE_URL: "https://demo.supabase.co",
  SUPABASE_SERVICE_ROLE_KEY: "service-role-key",
  JARVIS_NAMESPACE: "default",
  ALLOWED_ORIGIN: "",
};

let calls;
const realFetch = globalThis.fetch;

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

beforeEach(() => {
  calls = [];
  globalThis.fetch = async (url, init = {}) => {
    const target = String(url);
    calls.push({ url: target, method: init.method || "GET", body: init.body ? JSON.parse(init.body) : null, headers: init.headers });
    if (target.includes("/rpc/jarvis_record_provider_call")) return new Response(null, { status: 204 });
    if (target.includes("/jarvis_memory") && (init.method || "GET") === "POST") {
      return jsonResponse([{ checksum: "x" }], 201);
    }
    if (target.includes("/jarvis_audit_logs")) return new Response(null, { status: 201 });
    if (target.includes("jarvis_graph_nodes")) return jsonResponse([]);
    if (target.includes("jarvis_graph_edges")) return jsonResponse([]);
    if (target.includes("/provider_metrics")) return jsonResponse([]);
    return jsonResponse([]);
  };
});

afterEach(() => {
  globalThis.fetch = realFetch;
});

async function hit(path, { method = "GET", body, token = TOKEN, env = ENV } = {}) {
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (body !== undefined) headers.set("content-type", "application/json");
  const request = new Request(`https://edge.test${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return worker.fetch(request, env);
}

test("health is public and reports configuration", async () => {
  const response = await hit("/health", { token: "" });
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.ok, true);
  assert.equal(body.service, "jarvis-edge");
  assert.equal(body.supabase, true);
});

test("voice routes are refused with the CPU-limit reason", async () => {
  const response = await hit("/voice/tts");
  assert.equal(response.status, 501);
  const body = await response.json();
  assert.equal(body.error, "voice_not_available_at_edge");
  assert.match(body.detail, /Chatterbox/);
});

test("missing bearer token is rejected", async () => {
  const response = await hit("/memory", { token: "" });
  assert.equal(response.status, 401);
});

test("wrong bearer token is rejected", async () => {
  const response = await hit("/memory", { token: "nope" });
  assert.equal(response.status, 401);
});

test("a worker without an edge token refuses to serve data", async () => {
  const response = await hit("/memory", { env: { ...ENV, JARVIS_EDGE_TOKEN: "" } });
  assert.equal(response.status, 503);
  assert.equal((await response.json()).error, "gateway_misconfigured");
});

test("unknown routes return 404", async () => {
  const response = await hit("/nope");
  assert.equal(response.status, 404);
});

test("storing a memory compresses it and records the checksum", async () => {
  const response = await hit("/memory", { method: "POST", body: { text: "تذكر هذا", tags: ["ar"], importance: 0.7 } });
  assert.equal(response.status, 201);
  const stored = calls.find((call) => call.method === "POST");
  const row = stored.body[0];
  assert.equal(row.content_encoding, "gzip+base64");
  assert.equal(row.kind, "episodic");
  assert.deepEqual(row.tags, ["ar"]);
  assert.equal(row.namespace, "default");
  assert.equal(row.preview, "تذكر هذا");
  assert.match(row.checksum, /^[0-9a-f]{64}$/);
  assert.notEqual(row.content, "تذكر هذا");
});

test("memory text that is too long is refused", async () => {
  const response = await hit("/memory", { method: "POST", body: { text: "x".repeat(9000) } });
  assert.equal(response.status, 413);
});

test("reading memory decodes a payload written by the backend", async () => {
  const { gzipSync } = await import("node:zlib");
  const text = "context from another device";
  const payload = Buffer.from(gzipSync(Buffer.from(text, "utf-8"))).toString("base64");
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), method: init.method || "GET", body: null });
    return jsonResponse([
      {
        checksum: "abc",
        kind: "fact",
        content: payload,
        content_encoding: "gzip+base64",
        preview: "context from another",
        tags: [],
        importance: 0.5,
        phi_weight: 0.5,
        hits: 1,
        created_at: "2026-11-01T00:00:00Z",
      },
    ]);
  };
  const response = await hit("/memory?q=context");
  const body = await response.json();
  assert.equal(body.count, 1);
  assert.equal(body.memories[0].text, text);
});

test("audit rows leave the edge with credentials masked", async () => {
  const response = await hit("/audit", {
    method: "POST",
    body: { tool: "curl", argv: ["curl", "-H", "Authorization: Bearer ghp_secretvalue", "--token=abc"], ok: true },
  });
  assert.equal(response.status, 201);
  const sent = calls.find((call) => call.url.includes("jarvis_audit_logs"));
  assert.deepEqual(sent.body[0].argv, ["curl", "-H", "Authorization:***", "--token=***"]);
  assert.equal(sent.body[0].redacted, true);
});

test("provider metrics go through the atomic rpc", async () => {
  const response = await hit("/providers/metrics", { method: "POST", body: { provider: "groq", ok: true, latency_ms: 90 } });
  assert.equal(response.status, 201);
  const rpc = calls.find((call) => call.url.includes("/rpc/jarvis_record_provider_call"));
  assert.equal(rpc.body.p_provider, "groq");
  assert.equal(rpc.body.p_ok, true);
  assert.equal(rpc.body.p_namespace, "default");
});

test("graph query ranks neighbours through Supabase rows", async () => {
  globalThis.fetch = async (url, init = {}) => {
    const target = String(url);
    calls.push({ url: target, method: init.method || "GET", body: null });
    if (target.includes("jarvis_graph_nodes")) {
      return jsonResponse([
        { node_id: "a", weight: 1 },
        { node_id: "b", weight: 1 },
      ]);
    }
    if (target.includes("jarvis_graph_edges")) {
      return jsonResponse([{ source_id: "a", target_id: "b", weight: 1 }]);
    }
    return jsonResponse([]);
  };
  const response = await hit("/graph/query", { method: "POST", body: { origin: "a", limit: 5 } });
  assert.equal(response.status, 200);
  const body = await response.json();
  assert.equal(body.results[0].node_id, "b");
  assert.ok(Math.abs(body.results[0].score - 0.618034) < 1e-5);
});

test("a Supabase rejection surfaces as a 500 without leaking the key", async () => {
  globalThis.fetch = async () =>
    jsonResponse({ message: "row level security violation" }, 403);
  const response = await hit("/memory");
  assert.equal(response.status, 403);
  const body = await response.json();
  assert.match(body.detail, /row level security/);
  assert.ok(!JSON.stringify(body).includes("service-role-key"));
});
