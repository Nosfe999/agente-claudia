import assert from "node:assert/strict";
import test from "node:test";
import {check, dueSession} from "./worker.mjs";

const london = Date.parse("2026-12-03T07:20:00Z");
const active = {ENABLE_DISPATCH: "true", GITHUB_TOKEN: "test"};
function fixture(now, {age = 120, alerts = [], runs = [], dispatchStatus = 204, healthStatus = 200} = {}) {
  const calls = [];
  return {
    calls,
    fetch: async (url, options) => {
      calls.push([url, options]);
      if (url.includes("health.json")) {
        assert.equal(options.headers, undefined);
        return Response.json({updated: now / 1000 - age}, {status: healthStatus});
      }
      if (url.includes("alerts.json")) return Response.json(alerts);
      assert.equal(options.headers.Authorization, "Bearer test");
      if (url.includes("/runs?")) return Response.json({workflow_runs: runs});
      assert.equal(options.method, "POST");
      assert.deepEqual(JSON.parse(options.body), {ref: "main"});
      return new Response(null, {status: dispatchStatus});
    },
  };
}

test("market-local session keys follow deadlines, dates, weekends and DST", () => {
  for (const [iso, key] of [
    ["2026-12-02T23:15:00Z", "asia:2026-12-03"],
    ["2026-12-03T07:14:59Z", null],
    ["2026-12-03T07:15:00Z", "lon:2026-12-03"],
    ["2026-12-03T08:00:00Z", null],
    ["2026-12-03T12:45:00Z", "ny:2026-12-03"],
    ["2026-12-05T07:15:00Z", null],
    ["2026-07-08T06:15:00Z", "lon:2026-07-08"],
    ["2026-07-08T11:45:00Z", "ny:2026-07-08"],
  ]) assert.equal(dueSession(Date.parse(iso)), key, iso);
});

test("does not call Actions when data is fresh and London was accepted", async () => {
  const f = fixture(london, {alerts: [
    {session_key: "lon:2026-12-03", ntfy_accepted_ts: london / 1000, pushed: 1},
  ]});
  assert.equal((await check(active, london, f.fetch)).status, "healthy");
  assert.equal(f.calls.length, 2);
});

test("a missing session dispatches even if the last refresh was recent", async () => {
  const f = fixture(london);
  assert.deepEqual(await check(active, london, f.fetch),
    {status: "dispatched", reason: "session_pending", session: "lon:2026-12-03"});
});

test("does not enqueue during an active run or immediately after a recent dispatch", async () => {
  const updated_at = new Date(london - 60000).toISOString();
  for (const [run, status] of [
    [{status: "in_progress"}, "already_running"],
    [{status: "queued"}, "already_running"],
    [{status: "completed", event: "workflow_dispatch", updated_at}, "recent_run"],
  ]) {
    const f = fixture(london, {runs: [run]});
    assert.equal((await check(active, london, f.fetch)).status, status);
    assert.equal(f.calls.length, 3);
  }
});

test("stale data outside a session can trigger a cycle; dry run never posts", async () => {
  const now = london + 7200000;
  const f = fixture(now, {age: 600});
  assert.equal((await check({}, now, f.fetch)).status, "dry_run");
  assert.equal(f.calls.length, 1);
  assert.deepEqual(await check(active, now, f.fetch), {
    status: "dispatched", reason: "stale_health", session: null,
  });
});

test("requires the secret and reports a GitHub refusal", async () => {
  const f = fixture(london, {dispatchStatus: 403});
  await assert.rejects(check({ENABLE_DISPATCH: "true"}, london, f.fetch), /Falta el secreto/);
  await assert.rejects(check(active, london, f.fetch), /HTTP 403/);
});
