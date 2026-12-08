"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8");
assert.ok(source.includes("  initialize();"));
const context = vm.createContext({ window: { matchMedia: () => ({ matches: false }) } });
vm.runInContext(source.replace("  initialize();", "  globalThis.render = computeAccountReport; globalThis.users = computeUserReport; globalThis.period = preferredComputePeriod;"), context);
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

const reports = [
  {kind: "week", start: "2026-12-07", complete: false},
  {kind: "month", start: "2026-11-01", complete: true},
  {kind: "month", start: "2026-12-01", complete: false},
];
assert.equal(context.period(reports, ""), "month:2026-12-01", "first view uses this month even when the week is newer");
assert.equal(context.period(reports, "month:2026-11-01"), "month:2026-11-01", "refresh preserves the selected month");
assert.equal(context.period(reports, "week:2026-12-07"), "week:2026-12-07", "weekly reports remain selectable");
assert.equal(context.period([], ""), "");

const usage = {user: "<member>", server_ids: ["101", "47"], gpu_samples: 14, active_server_slots: 8,
  peak_gpus: 3, peak_vram_bytes: 4 * 2 ** 30, estimated_gpu_hours: 1.25, paired_intervals: 4,
  servers: [{server_id: "101", estimated_gpu_hours: 1, estimated_vram_gib_hours: null, peak_gpus: 2, peak_vram_bytes: 0}],
  days: [{date: "2026-12-08", server_ids: ["101", "47"], estimated_gpu_hours: .25, estimated_vram_gib_hours: 0, peak_gpus: 1, peak_vram_bytes: null}],
};
const monthly = {kind: "month", start: "2026-12-01", servers: [{id: "101", name: "A&B"}, {id: "47", name: "B"}],
  account_summary: {coverage: {expected_server_slots: 20, observed_server_slots: 16,
    total_card_samples: 32, observed_card_samples: 24, partial_card_samples: 2, unknown_card_samples: 1}, accounts: [usage]},
};
const users = context.users(monthly);
assert.match(users, /2026 年 12 月 · 各账号用量/);
assert.match(users, /1\.25/);
assert.match(users, /&lt;member&gt;/);
assert.doesNotMatch(users, /<member>/);
assert.match(users, /A&amp;B、B/);
assert.match(users, /不是精确作业时长，缺测不计为零/);
assert.match(users, /服务器采样 16 \/ 20 次/);
assert.match(users, /24 \/ 32 卡次/);
assert.match(users, /2 卡次进程记录不全/);
assert.match(users, /1 卡次完整性未知/);
assert.match(users, /<details class="compute-user-row"><summary>/);
assert.match(users, /<caption>每日用量<\/caption>/);
assert.match(users, /<caption>按服务器<\/caption>/);
assert.match(users, /<td>无法估算<\/td>/);
assert.match(users, /<td>0<\/td>/, "measured zero is distinct from missing");
assert.match(users, /<td>0 B<\/td>/);
assert.match(context.users({...monthly, account_summary: {accounts: [{...usage, peak_vram_is_lower_bound: true}]}}), /≥ 4 GiB/);
assert.match(context.users({...monthly, account_summary: {accounts: [{...usage, estimated_gpu_hours: .001}]}}), /&lt; 0\.01/);

const isolated = {...usage, user: "1001", server_ids: ["47"], estimated_gpu_hours: null, paired_intervals: 0, servers: [], days: []};
const partial = context.users({...monthly, account_summary: {accounts: [isolated]}});
assert.match(partial, /UID 1001 · B/);
assert.match(partial, /无法估算/);
assert.match(partial, /尚无可确认的连续采样区间/);
assert.doesNotMatch(partial, /NaN|undefined/);
assert.match(context.users({...monthly, account_summary: {coverage: {observed_card_samples: 2}, accounts: []}}), /本期未观测到有归属账号的 GPU 进程/);
assert.match(context.users({...monthly, account_summary: {coverage: {observed_card_samples: 0}, accounts: []}}), /暂无可用于账号统计的进程清单/);
assert.match(context.users({servers: [{name: "old"}]}), /这份报告未记录账号数据/, "old reports retain their prior display");
console.log("GPU account report rendering checks passed.");
