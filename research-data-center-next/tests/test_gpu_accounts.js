"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const context = {window: {}};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/gpu-accounts.js"), "utf8"), context);
const {summarize} = context.window.GPUAccounts;
const obs = "2026-11-30T12:30:00Z";
const task = (user, pid, used_memory_bytes) => ({user, pid, used_memory_bytes, job: "train", process: "python"});
const gpu = (index, processes, extra = {}) => ({index, processes, ...extra});
const host = (id, gpus, props = {}) => ({id, name: id, status: "online", stale: false, observed_at: obs, gpus, ...props});
const snapshot = { servers: [
  host("A", [
    gpu(0, [task("mei", 32, null), task("mei", 32, 8), task("41", 200, null)]),
    gpu(1, [task("mei", 32, 8), task("mei", 95, null), task("", 100, null)], {processes_omitted: 2}),
    gpu(2, null),
  ], {status: "partial"}),
  host("B", [gpu(0, [task("mei", 32, 4), task("41", 200, 1)])]),
  host("C", [gpu(0, [task("mei", 32, 200)])], {stale: true}),
  host("D", [gpu(0, [task("mei", 72, 300)])], {status: "unreachable", stale: true}),
  host("E", null, {status: "not_configured", observed_at: null, stale: true}),
]};
const stats = summarize(snapshot);
const mei = stats.rows[0];
assert.equal(mei.name, "mei");
assert.equal(mei.cards.size, 3);
assert.equal(mei.pids.size, 3, "same PID on two cards is one process, but different machines have distinct PIDs");
assert.equal(mei.tasks.length, 4);
assert.equal(mei.memory, 20, "process memory on each distinct GPU, each row counted only once");
assert.equal(mei.memoryKnown, 3, "missing memory must remain an unknown observation");
assert.equal(stats.currentCards, 4);
assert.equal(stats.currentRead, 3, "a GPU with no process snapshot has unknown coverage");
assert.equal(stats.currentOmitted, 2);
assert.equal(stats.nodes[0].unknownCoverage, 1, "legacy process lists have unknown omissions");
assert.equal(stats.rows.filter(row => row.name.startsWith("UID 41")).length, 2);
assert.equal(stats.rows.filter(row => !row.identified).length, 1);
assert.equal(stats.retained.length, 2);
assert.equal(stats.retained[0].rows[0].memory, 200, "expired node snapshots must remain separate");
assert.equal(stats.retained[1].rows[0].memory, 300);
const empty = summarize({servers:[host("A", [gpu(0, [])]), host("B", null), host("C", [gpu(0, [])], {stale: true})]});
assert.equal(empty.currentRead, 1, "fresh observed empty is distinguishable from an absent process list");
assert.equal(empty.rows.length, 0);
assert.equal(empty.retained.length, 0);
const old = summarize({servers:[host("A", [gpu(0, [task("a", 1, 20)])], {observed_at:null})]});
assert.equal(old.rows.length, 0, "undated observations cannot be shown as current");
assert.equal(old.retained.length, 1);
console.log("GPU accounts: multi-node and multi-card accounting, stale snapshots, coverage and missing identity passed.");
