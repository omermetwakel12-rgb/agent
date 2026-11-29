import assert from "node:assert/strict";
import { test } from "node:test";

import { redactArgv, rankNeighbours } from "../src/index.js";

test("redaction masks inline credentials but keeps the flag", () => {
  const out = redactArgv(["--token=abc123", "--limit", "5"]);
  assert.deepEqual(out, ["--token=***", "--limit", "5"]);
});

test("redaction masks the value that follows a secret flag", () => {
  const out = redactArgv(["--api-key", "sk-live-123", "status"]);
  assert.deepEqual(out, ["--api-key", "***", "status"]);
});

test("redaction masks provider-shaped tokens wherever they appear", () => {
  const out = redactArgv(["curl", `ghp_${"x".repeat(26)}`, "ok"]);
  assert.deepEqual(out, ["curl", "***", "ok"]);
});

test("redaction leaves ordinary arguments untouched", () => {
  const out = redactArgv(["jarvis", "bench", "--engine", "piper"]);
  assert.deepEqual(out, ["jarvis", "bench", "--engine", "piper"]);
});

test("redaction caps the argument list", () => {
  const out = redactArgv(Array.from({ length: 100 }, (_, i) => `arg${i}`));
  assert.equal(out.length, 64);
});

test("traversal ranks a direct neighbour above a two-hop neighbour", () => {
  const nodes = [
    { node_id: "a", weight: 1 },
    { node_id: "b", weight: 1 },
    { node_id: "c", weight: 1 },
  ];
  const edges = [
    { source_id: "a", target_id: "b", weight: 1 },
    { source_id: "b", target_id: "c", weight: 1 },
  ];
  const ranked = rankNeighbours(nodes, edges, "a", 3);
  assert.equal(ranked[0].node_id, "b");
  assert.equal(ranked[1].node_id, "c");
  assert.ok(ranked[0].score > ranked[1].score);
  assert.ok(Math.abs(ranked[0].score - 0.618034) < 1e-5);
});

test("traversal respects the depth limit", () => {
  const nodes = ["a", "b", "c", "d"].map((id) => ({ node_id: id, weight: 1 }));
  const edges = [
    { source_id: "a", target_id: "b", weight: 1 },
    { source_id: "b", target_id: "c", weight: 1 },
    { source_id: "c", target_id: "d", weight: 1 },
  ];
  const ranked = rankNeighbours(nodes, edges, "a", 2);
  assert.deepEqual(
    ranked.map((row) => row.node_id),
    ["b", "c"],
  );
});

test("traversal returns nothing for an unknown origin", () => {
  assert.deepEqual(rankNeighbours([{ node_id: "a", weight: 1 }], [], "zzz"), []);
});

test("heavier edges win at equal depth", () => {
  const nodes = ["a", "b", "c"].map((id) => ({ node_id: id, weight: 1 }));
  const edges = [
    { source_id: "a", target_id: "b", weight: 0.4 },
    { source_id: "a", target_id: "c", weight: 1.0 },
  ];
  const ranked = rankNeighbours(nodes, edges, "a", 1);
  assert.equal(ranked[0].node_id, "c");
});
