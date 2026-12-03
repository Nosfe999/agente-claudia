const REPO = "Nosfe999/agente-claudia";
const WORKFLOW = `https://api.github.com/repos/${REPO}/actions/workflows/agente.yml`;
const DATA = `https://raw.githubusercontent.com/${REPO}/data`;
const MAX_AGE_SECONDS = 600;

// Keep these aligned with agent/sessions.py. Local market clocks account for DST.
const SESSIONS = [
  ["asia", "Asia/Tokyo", 9 * 60],
  ["lon", "Europe/London", 8 * 60],
  ["ny", "America/New_York", 8 * 60 + 30],
].map(([key, timeZone, deadline]) => ({
  key, deadline,
  clock: new Intl.DateTimeFormat("en-GB", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
    weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }),
}));

export function dueSession(now) {
  for (const {key, deadline, clock} of SESSIONS) {
    const local = Object.fromEntries(clock.formatToParts(now).map(({type, value}) => [type, value]));
    const minute = Number(local.hour) * 60 + Number(local.minute);
    if (local.weekday !== "Sat" && local.weekday !== "Sun" &&
        minute >= deadline - 45 && minute < deadline) {
      return `${key}:${local.year}-${local.month}-${local.day}`;
    }
  }
  return null;
}

async function readData(name, now, request) {
  const response = await request(`${DATA}/${name}?check=${Math.floor(now / 60000)}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) throw new Error(`${name} HTTP ${response.status}`);
  return response.json();
}

export async function check(env, now = Date.now(), request = fetch) {
  let health;
  try {
    health = await readData("health.json", now, request);
  } catch (error) {
    console.warn("No se pudo leer el estado público", error.message);
  }

  const age = now / 1000 - health?.updated;
  const stale = !Number.isFinite(age) || age < -60 || age >= MAX_AGE_SECONDS;
  const session = health?.digest_only === false ? null : dueSession(now);
  let reason = stale ? "stale_health" : null;
  if (session) {
    try {
      const alerts = await readData("alerts.json", now, request);
      if (Array.isArray(alerts) && !alerts.some(
        alert => alert.session_key === session && alert.pushed && alert.ntfy_accepted_ts
      )) reason = "session_pending";
    } catch (error) {
      console.warn("No se pudo comprobar el aviso", session, error.message);
    }
  }
  if (!reason) return {status: "healthy", session};
  if (env.ENABLE_DISPATCH !== "true") return {status: "dry_run", reason, session};
  if (!env.GITHUB_TOKEN) throw new Error("Falta el secreto GITHUB_TOKEN");

  const headers = {
    Accept: "application/vnd.github+json",
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    "User-Agent": "claudia-scheduler",
  };
  const runs = await request(`${WORKFLOW}/runs?branch=main&per_page=20`, {
    headers, cache: "no-store", signal: AbortSignal.timeout(8000),
  });
  if (!runs.ok) throw new Error(`Listar ejecuciones: HTTP ${runs.status}`);
  const {workflow_runs: recent} = await runs.json();
  if (!Array.isArray(recent)) throw new Error("GitHub no devolvió la lista de ejecuciones");

  if (recent.some(run => run.status !== "completed")) {
    return {status: "already_running", reason, session};
  }
  // Give publication time to propagate and bound retries when a run fails rapidly.
  if (recent.some(run => (run.event === "workflow_dispatch" ||
      (run.conclusion === "success" && reason !== "session_pending")) &&
      now - Date.parse(run.updated_at) < 300000)) {
    return {status: "recent_run", reason, session};
  }

  const dispatch = await request(`${WORKFLOW}/dispatches`, {
    method: "POST", headers: {...headers, "Content-Type": "application/json"},
    body: JSON.stringify({ref: "main"}), signal: AbortSignal.timeout(8000),
  });
  if (!dispatch.ok) throw new Error(`Activar Claudia: HTTP ${dispatch.status}`);
  return {status: "dispatched", reason, session};
}

export default {
  async scheduled(_controller, env) {
    console.log(JSON.stringify(await check(env)));
  },
};
