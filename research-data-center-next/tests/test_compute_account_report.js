"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8");
assert.ok(source.includes("  initialize();"));
const context = vm.createContext({ window: { matchMedia: () => ({ matches: false }) } });
vm.runInContext(source.replace("  initialize();", "  globalThis.render = computeAccountReport;"), context);
const render = context.render;

function server(name, total, observed, partial = 0, accounts = []) {
  return { name, accounts, account_coverage: {
    total_card_samples: total, observed_card_samples: observed, partial_card_samples: partial,
  } };
}

const archived = render([{ name: "A", cards: [] }]);
assert.match(archived, /这份报告未记录账号数据/);
assert.doesNotMatch(archived, /<table/);
assert.match(render([server("A", 0, 0)]), /没有采到 GPU 设备记录/);
const missing = render([server("A", 5, 0)]);
assert.match(missing, /暂无可用于账号统计的进程清单/);
const empty = render([server("A", 5, 3, 1)]);
assert.match(empty, /共观察 5 卡次，其中 3 卡次取得进程清单/);
assert.match(empty, /1 卡次缺少部分进程记录/);
assert.match(empty, /已取得的清单中没有可归属账号的进程/);
assert.doesNotMatch(empty, /<table/);

const account = { user: "<account>", active_slots: 1, gpu_samples: 1, peak_gpus: 1, peak_processes: 2 };
const rows = render([
  server("A&B", 1, 1, 0, [{ ...account, peak_vram_bytes: null }]),
  server("C", 1, 1, 0, [{ ...account, peak_vram_bytes: 0 }]),
]);
assert.equal((rows.match(/&lt;account&gt;/g) || []).length, 2);
assert.doesNotMatch(rows, /<account>/);
assert.match(rows, /A&amp;B/);
assert.match(rows, /<td>未记录<\/td>/);
assert.match(rows, /<td>0 B<\/td>/);
console.log("GPU account report rendering checks passed.");
