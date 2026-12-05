import assert from "node:assert/strict";
import test from "node:test";
import {analyze, check} from "./worker.mjs";

const t0 = Date.parse("2026-12-04T20:00:00Z");
const venues = {binance: 50_000, coinbase: 50_020, kraken: 49_990};
const prices = {binance: 48_400, coinbase: 48_419, kraken: 48_395};

test("detects a broad move only when at least two venues confirm it", () => {
  const history = [{ts: t0, venues}];
  const events = analyze({ts: t0 + 5 * 60_000, venues: prices}, history, {now: t0 + 5 * 60_000});
  assert.equal(events.find(x => x.kind === "market_move")?.direction, "bajista");
  const oneVenue = analyze({ts: t0 + 5 * 60_000, venues: {...prices, coinbase: 50_020, kraken: 49_990}}, history, {now: t0 + 5 * 60_000});
  assert.equal(oneVenue.some(x => x.kind === "market_move"), false);
});

test("flags a cross-source outlier without calling it a broker error", () => {
  const events = analyze({ts: t0, venues: {binance: 48_000, coinbase: 48_050, kraken: 41_700}}, [], {now: t0});
  assert.equal(events[0].kind, "venue_divergence");
  assert.equal(events[0].outliers[0].id, "kraken");
});

test("does not signal on stale baselines or insufficient overlap", () => {
  const stale = [{ts: t0, venues}];
  const events = analyze({ts: t0 + 20 * 60_000, venues: prices}, stale, {now: t0 + 20 * 60_000});
  assert.equal(events.some(x => x.kind === "market_move"), false);
});

function response(body, status = 200) {
  return {ok: status >= 200 && status < 300, status, json: async () => body};
}

function fixture(current, old = venues) {
  const state = new Map([["btc-fast-watch:snapshots", JSON.stringify([{ts: t0, venues: old}])]]);
  const requests = [];
  const request = async (url, options = {}) => {
    requests.push({url, options});
    if (url.includes("binance.vision")) return response({price: String(current.binance)});
    if (url.includes("coinbase.com")) return response({price: String(current.coinbase)});
    if (url.includes("kraken.com")) return response({result: {XXBTZUSD: {c: [String(current.kraken)]}}});
    if (url.includes("ntfy.sh")) return response({id: "test"}, 200);
    throw new Error(`URL inesperada: ${url}`);
  };
  const kv = {
    get: async key => state.get(key) ?? null,
    put: async (key, value) => state.set(key, value),
  };
  return {request, requests, state, env: {MARKET_WATCH_STATE: kv, ALERTS_ENABLED: "true", NTFY_TOPIC: "topic-test"}};
}

test("sends an immediate ntfy alert when two public venues confirm a drop", async () => {
  const f = fixture(prices);
  const result = await check(f.env, {now: t0 + 5 * 60_000, request: f.request});
  assert.equal(result.status, "sent");
  const notification = f.requests.find(x => x.url.includes("ntfy.sh"));
  assert.ok(notification);
  assert.match(notification.options.body, /bajista confirmado en 3 fuentes/);
  assert.match(notification.options.body, /no identifica causa/);
});

test("an upward market alert does not carry a downward chart tag", async () => {
  const f = fixture({binance: 51_700, coinbase: 51_720, kraken: 51_690});
  const result = await check(f.env, {now: t0 + 5 * 60_000, request: f.request});
  assert.equal(result.status, "sent");
  const notification = f.requests.find(x => x.url.includes("ntfy.sh"));
  assert.equal(notification.options.headers.Tags, "chart_with_upwards_trend");
  assert.match(notification.options.body, /Movimiento alcista/);
});

test("deduplicates a sustained event during the alert cooldown", async () => {
  const f = fixture(prices);
  assert.equal((await check(f.env, {now: t0 + 5 * 60_000, request: f.request})).status, "sent");
  const second = await check(f.env, {now: t0 + 6 * 60_000, request: f.request});
  assert.equal(second.status, "cooldown");
  assert.equal(f.requests.filter(x => x.url.includes("ntfy.sh")).length, 1);
});

test("stores history and stays silent when thresholds are not reached", async () => {
  const f = fixture({binance: 49_500, coinbase: 49_510, kraken: 49_490});
  const result = await check(f.env, {now: t0 + 5 * 60_000, request: f.request});
  assert.equal(result.status, "quiet");
  assert.ok(JSON.parse(f.state.get("btc-fast-watch:snapshots")).length > 1);
  assert.equal(f.requests.some(x => x.url.includes("ntfy.sh")), false);
});

test("fails closed when fewer than two exchange feeds answer", async () => {
  const f = fixture(prices);
  f.request = async url => url.includes("binance.vision")
    ? response({price: "48000"})
    : response({}, 503);
  const result = await check(f.env, {now: t0 + 5 * 60_000, request: f.request});
  assert.equal(result.status, "insufficient_sources");
});

