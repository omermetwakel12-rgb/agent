/**
 * JARVIS edge gateway.
 *
 * One Worker, no npm dependencies, no bundler: it authenticates a bearer token,
 * talks to Supabase over PostgREST, and answers the read-heavy questions a phone
 * asks while it is waking up (graph neighbours, recent memory, provider usage).
 *
 * Deliberately excluded: speech synthesis. Chatterbox and Piper need seconds of
 * CPU and hundreds of megabytes of model weights. Workers get milliseconds, so
 * `/voice/*` answers 501 with that reason instead of silently timing out.
 */

const PHI_INV = 1 / ((1 + Math.sqrt(5)) / 2);
const MAX_BODY_BYTES = 64 * 1024;
const MAX_TEXT_CHARS = 8000;
const MAX_TAGS = 16;
const TRAVERSAL_DEPTH = 3;
const TRAVERSAL_NODES = 500;
const TRAVERSAL_EDGES = 2000;

const SECRET_KEY = /(token|secret|password|passwd|api[_-]?key|authorization|bearer|credential)/i;
const SECRET_VALUE = /^(gh[pousr]_|github_pat_|sk-|xox[abp]-|AIza|eyJhbGciOi)/;

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      ...extra,
    },
  });
}

function fail(status, code, detail) {
  return json({ ok: false, error: code, detail }, status);
}

function corsHeaders(env, request) {
  const allowed = env.ALLOWED_ORIGIN || "";
  const origin = request.headers.get("Origin") || "";
  if (!allowed || origin !== allowed) return {};
  return {
    "access-control-allow-origin": allowed,
    "access-control-allow-methods": "GET,POST,OPTIONS",
    "access-control-allow-headers": "authorization,content-type",
    "access-control-max-age": "600",
    vary: "Origin",
  };
}

async function sha256Hex(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Compare secrets without leaking length or position through timing. */
async function tokenMatches(provided, expected) {
  if (!provided || !expected) return false;
  const [a, b] = await Promise.all([sha256Hex(provided), sha256Hex(expected)]);
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function authorized(request, env) {
  const header = request.headers.get("Authorization") || "";
  const token = header.startsWith("Bearer ") ? header.slice(7).trim() : "";
  return tokenMatches(token, env.JARVIS_EDGE_TOKEN);
}

function supaUrl(env, path) {
  return `${env.SUPABASE_URL.replace(/\/+$/, "")}/rest/v1/${path}`;
}

async function supa(env, path, init = {}) {
  const key = env.SUPABASE_SERVICE_ROLE_KEY;
  const response = await fetch(supaUrl(env, path), {
    ...init,
    headers: {
      apikey: key,
      Authorization: `Bearer ${key}`,
      "content-type": "application/json",
      accept: "application/json",
      ...(init.headers || {}),
    },
  });
  const text = await response.text();
  let body = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) {
    const detail = body && body.message ? body.message : String(body || response.statusText);
    const error = new Error(`supabase ${response.status}: ${detail}`);
    error.status = response.status;
    error.body = body;
    throw error;
  }
  return body;
}

async function gzipBase64(text) {
  const stream = new Blob([new TextEncoder().encode(text)]).stream().pipeThrough(new CompressionStream("gzip"));
  const buffer = new Uint8Array(await new Response(stream).arrayBuffer());
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < buffer.length; i += chunk) {
    binary += String.fromCharCode(...buffer.subarray(i, i + chunk));
  }
  return btoa(binary);
}

/** Decode a payload written by either this worker (gzip) or the backend (zlib). */
async function decodePayload(payload, encoding) {
  const binary = atob(payload);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  const format = encoding === "zlib+base64" ? "deflate" : "gzip";
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream(format));
  return new Response(stream).text();
}

/** Mask anything that looks like a credential before it reaches the log. */
export function redactArgv(argv) {
  if (!Array.isArray(argv)) return [];
  const out = [];
  let hideNext = false;
  for (const raw of argv.slice(0, 64)) {
    const item = String(raw).slice(0, 400);
    if (hideNext) {
      out.push("***");
      hideNext = false;
      continue;
    }
    const eq = item.indexOf("=");
    if (eq > 0 && SECRET_KEY.test(item.slice(0, eq))) {
      out.push(`${item.slice(0, eq)}=***`);
      continue;
    }
    if (SECRET_KEY.test(item)) {
      // "Authorization: Bearer xyz" and "--password hunter2" both need masking;
      // only a bare flag can be followed by its value in the next argument.
      const inline = item.match(/^([^:=\s]+[:=\s])/);
      if (inline) {
        out.push(`${inline[1]}***`);
        continue;
      }
      out.push(item);
      hideNext = true;
      continue;
    }
    out.push(SECRET_VALUE.test(item) ? "***" : item);
  }
  return out;
}

async function readBody(request) {
  const declared = Number(request.headers.get("content-length") || "0");
  if (declared > MAX_BODY_BYTES) throw Object.assign(new Error("body too large"), { status: 413 });
  const text = await request.text();
  if (text.length > MAX_BODY_BYTES) throw Object.assign(new Error("body too large"), { status: 413 });
  if (!text.trim()) return {};
  try {
    return JSON.parse(text);
  } catch {
    throw Object.assign(new Error("body is not valid JSON"), { status: 400 });
  }
}

function namespaceOf(payload, env) {
  const value = (payload && payload.namespace) || env.JARVIS_NAMESPACE || "default";
  return String(value).slice(0, 64);
}

/** Breadth-first traversal with golden-ratio decay, mirroring core/graph.py. */
export function rankNeighbours(nodes, edges, origin, depth = TRAVERSAL_DEPTH) {
  const adjacency = new Map();
  for (let i = 0; i < edges.length && i < TRAVERSAL_EDGES; i += 1) {
    const edge = edges[i];
    if (!adjacency.has(edge.source_id)) adjacency.set(edge.source_id, []);
    adjacency.get(edge.source_id).push(edge);
  }
  const weights = new Map(nodes.map((node) => [node.node_id, Number(node.weight) || 1]));
  if (!weights.has(origin)) return [];
  const scores = new Map([[origin, weights.get(origin) || 1]]);
  const levels = new Map([[origin, 0]]);
  const queue = [origin];
  while (queue.length) {
    const current = queue.shift();
    const level = levels.get(current) || 0;
    if (level >= depth) continue;
    const base = scores.get(current) || 0;
    for (const edge of adjacency.get(current) || []) {
      if (scores.size > TRAVERSAL_NODES) break;
      const candidate = base * (Number(edge.weight) || 1) * PHI_INV;
      if (candidate <= (scores.get(edge.target_id) || 0)) continue;
      scores.set(edge.target_id, candidate);
      levels.set(edge.target_id, level + 1);
      queue.push(edge.target_id);
    }
  }
  return [...scores.entries()]
    .filter(([id]) => id !== origin)
    .map(([id, score]) => ({ node_id: id, score: Number(score.toFixed(6)) }))
    .sort((a, b) => b.score - a.score || a.node_id.localeCompare(b.node_id));
}

async function handle(request, env, url) {
  const ns = env.JARVIS_NAMESPACE || "default";

  if (url.pathname === "/health") {
    return json({
      ok: true,
      service: "jarvis-edge",
      time: new Date().toISOString(),
      supabase: Boolean(env.SUPABASE_URL && env.SUPABASE_SERVICE_ROLE_KEY),
      namespace: ns,
    });
  }

  if (url.pathname.startsWith("/voice")) {
    return fail(
      501,
      "voice_not_available_at_edge",
      "Speech engines run on the backend host. Workers cap at 10 ms CPU (50 ms paid), " +
        "and Chatterbox needs seconds of CPU plus model weights, so it is excluded here by design.",
    );
  }

  if (!env.JARVIS_EDGE_TOKEN) {
    return fail(503, "gateway_misconfigured", "JARVIS_EDGE_TOKEN is not set; refusing to serve.");
  }
  if (!(await authorized(request, env))) {
    return fail(401, "unauthorized", "Send Authorization: Bearer <JARVIS_EDGE_TOKEN>.");
  }
  if (!env.SUPABASE_URL || !env.SUPABASE_SERVICE_ROLE_KEY) {
    return fail(503, "storage_misconfigured", "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required.");
  }

  const method = request.method.toUpperCase();
  const path = url.pathname.replace(/\/+$/, "");

  if (method === "GET" && path === "/graph/nodes") {
    const filter = encodeURIComponent(ns);
    const kind = url.searchParams.get("kind");
    const limit = Math.min(Number(url.searchParams.get("limit") || 200), 500);
    const kindFilter = kind ? `&kind=eq.${encodeURIComponent(kind)}` : "";
    const rows = await supa(
      env,
      `jarvis_graph_nodes?select=node_id,kind,label,weight,meta&namespace=eq.${filter}${kindFilter}&limit=${limit}`,
    );
    return json({ ok: true, namespace: ns, nodes: rows });
  }

  if (method === "GET" && path === "/graph/edges") {
    const filter = encodeURIComponent(ns);
    const limit = Math.min(Number(url.searchParams.get("limit") || 500), 2000);
    const rows = await supa(
      env,
      `jarvis_graph_edges?select=source_id,target_id,kind,weight&namespace=eq.${filter}&limit=${limit}`,
    );
    return json({ ok: true, namespace: ns, edges: rows });
  }

  if (method === "POST" && path === "/graph/query") {
    const payload = await readBody(request);
    const origin = String(payload.origin || "");
    if (!origin) return fail(400, "missing_origin", "Send { origin: '<node id>' }.");
    const space = namespaceOf(payload, env);
    const filter = encodeURIComponent(space);
    const [nodes, edges] = await Promise.all([
      supa(env, `jarvis_graph_nodes?select=node_id,weight&namespace=eq.${filter}&limit=${TRAVERSAL_NODES}`),
      supa(
        env,
        `jarvis_graph_edges?select=source_id,target_id,weight&namespace=eq.${filter}&limit=${TRAVERSAL_EDGES}`,
      ),
    ]);
    const depth = Math.min(Math.max(Number(payload.depth || TRAVERSAL_DEPTH), 1), TRAVERSAL_DEPTH);
    const ranked = rankNeighbours(nodes, edges, origin, depth);
    const limit = Math.min(Number(payload.limit || 20), 100);
    return json({
      ok: true,
      namespace: space,
      origin,
      phi: Number((1 / PHI_INV).toFixed(6)),
      depth,
      results: ranked.slice(0, limit),
    });
  }

  if (method === "GET" && path === "/memory") {
    const space = url.searchParams.get("namespace") || ns;
    const filter = encodeURIComponent(space);
    const limit = Math.min(Number(url.searchParams.get("limit") || 20), 50);
    const query = (url.searchParams.get("q") || "").trim().slice(0, 120);
    const search = query ? `&preview=ilike.*${encodeURIComponent(query)}*` : "";
    const rows = await supa(
      env,
      `jarvis_memory?select=checksum,namespace,kind,content,content_encoding,preview,tags,importance,phi_weight,hits,created_at` +
        `&namespace=eq.${filter}${search}&order=phi_weight.desc&limit=${limit}`,
    );
    const memories = [];
    for (const row of rows) {
      const text = await decodePayload(row.content, row.content_encoding).catch(() => row.preview || "");
      memories.push({
        checksum: row.checksum,
        kind: row.kind,
        tags: row.tags || [],
        importance: row.importance,
        phi_weight: row.phi_weight,
        hits: row.hits,
        created_at: row.created_at,
        preview: row.preview,
        text: String(text).slice(0, 2000),
        truncated: String(text).length > 2000,
      });
    }
    return json({ ok: true, namespace: space, count: memories.length, memories });
  }

  if (method === "POST" && path === "/memory") {
    const payload = await readBody(request);
    const text = typeof payload.text === "string" ? payload.text.trim() : "";
    if (!text) return fail(400, "missing_text", "Send { text: '...' }.");
    if (text.length > MAX_TEXT_CHARS) {
      return fail(413, "text_too_long", `Keep memories under ${MAX_TEXT_CHARS} characters.`);
    }
    const kind = ["episodic", "semantic", "preference", "fact", "note", "procedural"].includes(payload.kind)
      ? payload.kind
      : "episodic";
    const tags = Array.isArray(payload.tags) ? payload.tags.slice(0, MAX_TAGS).map((t) => String(t).slice(0, 48)) : [];
    const importance = Math.min(Math.max(Number(payload.importance ?? 0.5), 0), 1);
    const space = namespaceOf(payload, env);
    const row = {
      namespace: space,
      kind,
      checksum: await sha256Hex(`${kind}\u0000${text}`),
      content: await gzipBase64(text),
      content_encoding: "gzip+base64",
      preview: text.replace(/\s+/g, " ").slice(0, 160),
      tags,
      importance,
      phi_weight: importance,
      source: "edge",
    };
    const inserted = await supa(env, "jarvis_memory?on_conflict=namespace,checksum", {
      method: "POST",
      headers: { Prefer: "resolution=merge-duplicates,return=representation" },
      body: JSON.stringify([row]),
    });
    return json({ ok: true, stored: Array.isArray(inserted) ? inserted.length : 0, checksum: row.checksum }, 201);
  }

  if (method === "POST" && path === "/audit") {
    const payload = await readBody(request);
    const tool = typeof payload.tool === "string" ? payload.tool.trim().slice(0, 120) : "";
    if (!tool) return fail(400, "missing_tool", "Send { tool: '<name>', argv: [...] }.");
    const row = {
      namespace: namespaceOf(payload, env),
      actor: String(payload.actor || "jarvis").slice(0, 64),
      tool,
      provider: payload.provider ? String(payload.provider).slice(0, 64) : null,
      argv: redactArgv(payload.argv || []),
      redacted: true,
      ok: payload.ok === undefined ? null : Boolean(payload.ok),
      exit_code: Number.isFinite(Number(payload.exit_code)) ? Number(payload.exit_code) : null,
      duration_ms: Number.isFinite(Number(payload.duration_ms)) ? Number(payload.duration_ms) : null,
      error: payload.error ? String(payload.error).slice(0, 500) : null,
      request_id: payload.request_id ? String(payload.request_id).slice(0, 64) : null,
    };
    await supa(env, "jarvis_audit_logs", {
      method: "POST",
      headers: { Prefer: "return=minimal" },
      body: JSON.stringify([row]),
    });
    return json({ ok: true, logged: true, argv: row.argv }, 201);
  }

  if (method === "GET" && path === "/providers/metrics") {
    const space = url.searchParams.get("namespace") || ns;
    const day = url.searchParams.get("day");
    const provider = url.searchParams.get("provider");
    const limit = Math.min(Number(url.searchParams.get("limit") || 100), 500);
    const parts = [`namespace=eq.${encodeURIComponent(space)}`];
    if (day) parts.push(`day=eq.${encodeURIComponent(day)}`);
    if (provider) parts.push(`provider=eq.${encodeURIComponent(provider)}`);
    const rows = await supa(
      env,
      `provider_metrics?select=provider,provider_kind,day,calls,successes,failures,total_tokens,total_latency_ms,cost_tier,last_error` +
        `&${parts.join("&")}&order=day.desc&limit=${limit}`,
    );
    return json({ ok: true, namespace: space, count: rows.length, metrics: rows });
  }

  if (method === "POST" && path === "/providers/metrics") {
    const payload = await readBody(request);
    const provider = typeof payload.provider === "string" ? payload.provider.trim().slice(0, 64) : "";
    if (!provider) return fail(400, "missing_provider", "Send { provider: '<name>' }.");
    await supa(env, "rpc/jarvis_record_provider_call", {
      method: "POST",
      body: JSON.stringify({
        p_provider: provider,
        p_kind: String(payload.kind || "model").slice(0, 16),
        p_ok: payload.ok === undefined ? true : Boolean(payload.ok),
        p_latency_ms: Number.isFinite(Number(payload.latency_ms)) ? Number(payload.latency_ms) : 0,
        p_tokens: Number.isFinite(Number(payload.tokens)) ? Number(payload.tokens) : 0,
        p_cost_tier: ["free", "free_quota", "paid"].includes(payload.cost_tier) ? payload.cost_tier : "free",
        p_error: payload.error ? String(payload.error).slice(0, 300) : null,
        p_namespace: namespaceOf(payload, env),
      }),
    });
    return json({ ok: true, recorded: provider }, 201);
  }

  return fail(404, "unknown_route", `${method} ${path} is not part of the edge surface.`);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = corsHeaders(env, request);
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors });
    }
    try {
      const response = await handle(request, env, url);
      for (const [key, value] of Object.entries(cors)) response.headers.set(key, value);
      return response;
    } catch (error) {
      const status = Number(error && error.status) || 500;
      const detail = error && error.message ? String(error.message).slice(0, 300) : "unexpected error";
      if (status >= 500) console.error("edge failure", url.pathname, detail);
      return json({ ok: false, error: "internal_error", detail }, status, cors);
    }
  },
};
