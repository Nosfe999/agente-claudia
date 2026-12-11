const VENUES = [
  {
    id: "binance",
    label: "Binance BTCUSDT",
    url: "https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDT",
    read: data => Number(data.price),
  },
  {
    id: "coinbase",
    label: "Coinbase BTC-USD",
    url: "https://api.exchange.coinbase.com/products/BTC-USD/ticker",
    read: data => Number(data.price),
  },
  {
    id: "kraken",
    label: "Kraken XBTUSD",
    url: "https://api.kraken.com/0/public/Ticker?pair=XBTUSD",
    read: data => {
      const ticker = Object.values(data?.result || {})[0];
      return Number(ticker?.c?.[0]);
    },
  },
];

const STATE_KEY = "btc-fast-watch:snapshots";
const HISTORY_MS = 12 * 60_000;
const BASELINE_MIN_MS = 4 * 60_000;
const BASELINE_MAX_MS = 7 * 60_000;
const ALERT_COOLDOWN_SECONDS = 30 * 60;

function finitePositive(value) {
  return Number.isFinite(value) && value > 0;
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  if (!sorted.length) return null;
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

export function analyze(current, history, {
  movePct = 3,
  divergencePct = 1.5,
  now = Date.now(),
} = {}) {
  const baseline = [...history]
    .filter(item => {
      const age = now - item.ts;
      return age >= BASELINE_MIN_MS && age <= BASELINE_MAX_MS;
    })
    .sort((a, b) => Math.abs(now - a.ts - 5 * 60_000) - Math.abs(now - b.ts - 5 * 60_000))[0];

  const events = [];
  if (baseline) {
    const changes = Object.entries(current.venues)
      .filter(([id, price]) => finitePositive(baseline.venues?.[id]) && finitePositive(price))
      .map(([id, price]) => ({
        id,
        price,
        pct: (price / baseline.venues[id] - 1) * 100,
      }));
    const down = changes.filter(item => item.pct <= -movePct);
    const up = changes.filter(item => item.pct >= movePct);
    if (down.length >= 2 || up.length >= 2) {
      const direction = down.length >= 2 ? "bajista" : "alcista";
      events.push({
        key: `market-${direction}`,
        kind: "market_move",
        direction,
        changes: direction === "bajista" ? down : up,
        baselineTs: baseline.ts,
      });
    }
  }

  const available = Object.entries(current.venues)
    .filter(([, price]) => finitePositive(price));
  const center = median(available.map(([, price]) => price));
  if (available.length >= 2 && finitePositive(center)) {
    const outliers = available
      .map(([id, price]) => ({id, price, deviationPct: (price / center - 1) * 100}))
      .filter(item => Math.abs(item.deviationPct) >= divergencePct);
    if (outliers.length) {
      events.push({key: "venue-divergence", kind: "venue_divergence", center, outliers});
    }
  }
  return events;
}

async function getQuotes(request) {
  const results = await Promise.allSettled(VENUES.map(async venue => {
    const response = await request(venue.url, {
      headers: {"Accept": "application/json"},
      signal: AbortSignal.timeout(7000),
    });
    if (!response.ok) throw new Error(`${venue.id} HTTP ${response.status}`);
    const price = venue.read(await response.json());
    if (!finitePositive(price)) throw new Error(`${venue.id} precio inválido`);
    return [venue.id, price];
  }));
  return Object.fromEntries(results
    .filter(result => result.status === "fulfilled")
    .map(result => result.value));
}

function formatAlert(events, snapshot) {
  const prices = Object.entries(snapshot.venues)
    .map(([id, value]) => `${id}: $${value.toLocaleString("en-US", {maximumFractionDigits: 2})}`)
    .join(" | ");
  const lines = ["BTC | monitor experimental", new Date(snapshot.ts).toISOString(), prices];
  for (const event of events) {
    if (event.kind === "market_move") {
      lines.push(`Movimiento ${event.direction} confirmado en ${event.changes.length} fuentes:`);
      lines.push(event.changes.map(x => `${x.id} ${x.pct.toFixed(2)}%`).join(" | "));
      lines.push("Cambio de precio; no identifica causa ni constituye entrada.");
    } else {
      lines.push(`Desvío entre fuentes: ${event.outliers.map(x => `${x.id} ${x.deviationPct.toFixed(2)}%`).join(" | ")}`);
      lines.push(`Mediana observada: $${event.center.toLocaleString("en-US", {maximumFractionDigits: 2})}. Verificar la cotización del broker por separado.`);
    }
  }
  return lines.join("\n");
}

export async function check(env, {now = Date.now(), request = fetch, store = env.MARKET_WATCH_STATE} = {}) {
  const venues = await getQuotes(request);
  if (Object.keys(venues).length < 2) {
    return {status: "insufficient_sources", sourceCount: Object.keys(venues).length};
  }
  const snapshot = {ts: now, venues};
  let history = [];
  try {
    history = JSON.parse(await store.get(STATE_KEY) || "[]");
    if (!Array.isArray(history)) history = [];
    history = history.filter(item => item && Number.isFinite(item.ts) && item.ts <= now && now-item.ts <= HISTORY_MS && item.venues);
  } catch (error) {
    throw new Error("No se pudo leer el historial del monitor", {cause:error});
  }

  const events = analyze(snapshot, history, {
    movePct: Number(env.MOVE_THRESHOLD_PCT) || 3,
    divergencePct: Number(env.DIVERGENCE_THRESHOLD_PCT) || 1.5,
    now,
  });
  const updatedHistory = [...history.filter(item=>item.ts!==now), snapshot].filter(item => now - item.ts <= HISTORY_MS);
  await store.put(STATE_KEY, JSON.stringify(updatedHistory), {expirationTtl: 900});
  if (!events.length) return {status: "quiet", sourceCount: Object.keys(venues).length};
  if (env.ALERTS_ENABLED !== "true") return {status: "dry_run", events};
  if (!env.NTFY_TOPIC) throw new Error("Falta el secreto NTFY_TOPIC");

  const eligible = [];
  for (const event of events) {
    const last = Number(await store.get(`alert:${event.key}`)) || 0;
    if (now / 1000 - last >= ALERT_COOLDOWN_SECONDS) eligible.push(event);
  }
  if (!eligible.length) return {status: "cooldown", events};
  const hasDownMove = eligible.some(event => event.kind === "market_move" && event.direction === "bajista");
  const hasUpMove = eligible.some(event => event.kind === "market_move" && event.direction === "alcista");
  const trendTag = hasDownMove && !hasUpMove
    ? "chart_with_downwards_trend"
    : hasUpMove && !hasDownMove
      ? "chart_with_upwards_trend"
      : "warning";

  const send = await request(`https://ntfy.sh/${encodeURIComponent(env.NTFY_TOPIC)}`, {
    method: "POST",
    redirect: "manual",
    headers: {
      "Title": "BTC: movimiento extraordinario",
      "Priority": "urgent",
      "Tags": trendTag,
      "Content-Type": "text/plain; charset=utf-8",
      ...(env.NTFY_TOKEN ? {Authorization: `Bearer ${env.NTFY_TOKEN}`} : {}),
    },
    body: formatAlert(eligible, snapshot),
    signal: AbortSignal.timeout(7000),
  });
  if (!send.ok) throw new Error(`ntfy HTTP ${send.status}`);

  await Promise.all(eligible.map(event => store.put(
    `alert:${event.key}`, String(Math.floor(now / 1000)), {expirationTtl: ALERT_COOLDOWN_SECONDS},
  )));

  return {status: "sent", events: eligible};
}

// Read-only migration bridge. Retain prior cooldowns throughout the overlap
// window; after that, all valid cooldowns originate in SQLite.
export async function migrationStore(storage, legacy, now=Date.now()) {
  const marker="migration:started";
  let started=await storage.get(marker);
  if(!Number.isFinite(started)){
    if(legacy && (await storage.get(STATE_KEY))==null){
      try {
        const old=await legacy.get(STATE_KEY);
        if(old!=null){
          const rows=JSON.parse(old);
          if(Array.isArray(rows))await storage.put(STATE_KEY,JSON.stringify(rows.filter(x=>x&&Number.isFinite(x.ts)&&x.ts<=now&&now-x.ts<=HISTORY_MS&&x.venues)));
        }
      } catch(error) {
        console.warn("BTCm legacy history unavailable; starting a new rolling window");
      }
    }
    started=now;
    await storage.put(marker,started);
  }
  return {
    async get(key){
      const current=await storage.get(key);
      if(legacy && key.startsWith("alert:") && now-started<=35*60_000){
        const old=await legacy.get(key);
        return String(Math.max(Number(current)||0,Number(old)||0));
      }
      return current;
    },
    put:(key,value)=>storage.put(key,value)
  };
}
// SQLite-backed Durable Object. The number of persistent keys is bounded:
// one rolling history and at most three cooldowns. No Cloudflare Workers KV.
export class BTCMonitor {
  constructor(ctx, env) {
    this.ctx=ctx;
    this.env=env;
  }
  async fetch(req) {
    if(req.method!=="POST"||new URL(req.url).pathname!=="/tick")return new Response("Not found",{status:404});
    return this.ctx.blockConcurrencyWhile(async()=>{
      try {
        const storage=this.ctx.storage;
        const now=Date.now();
        const store=await migrationStore(storage,this.env.LEGACY_MARKET_STATE,now);
        const result=await check(this.env,{store,now});
        return Response.json(result);
      } catch(error) {
        console.error("BTC monitor cycle failed",String(error.message));
        return Response.json({status:"error"},{status:503});
      }
    });
  }
}
export default {
  async scheduled(_controller, env) {
    try {
      if(!env.BTC_MONITOR)throw new Error("BTC_MONITOR binding missing");
      const stub=env.BTC_MONITOR.get(env.BTC_MONITOR.idFromName("btcm-v1"));
      const response=await stub.fetch("https://btcm.internal/tick",{method:"POST"});
      const result=await response.json();
      console.log(JSON.stringify({event:"btcm_tick",storage:"durable-object-sqlite",...result}));
      if(!response.ok)throw new Error("BTC monitor HTTP "+response.status);
    } catch (error) {
      console.error("BTC fast-watch falló", error.message);
      throw error;
    }
  },
};
