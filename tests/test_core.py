import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

from agent import config, llm, signals, sources  # noqa: E402
from agent import run as runmod  # noqa: E402


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_network_positioning(monkeypatch, tmp_path):
    """Los tests no tocan la red: las capas de red fallan por defecto (el agente debe seguir funcionando)."""
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    def boom(*a, **k):
        raise RuntimeError("sin red en tests")
    monkeypatch.setattr(sources, "get", boom)
    monkeypatch.setattr(sources, "yahoo_candles", boom)


def bars(n=200, jump=0.0, age_min=0, seed=1):
    import random
    random.seed(seed)
    now = time.time() - age_min * 60
    c, out = 2000.0, []
    for i in range(n):
        c += random.gauss(0, 0.3)
        out.append({"t": now - (n - 1 - i) * 900, "o": c, "h": c + 0.3, "l": c - 0.3, "c": c})
    for k in range(1, 5):  # salto en la última hora
        out[-5 + k]["c"] += jump * k / 4
        out[-5 + k]["h"] += jump * k / 4
        out[-5 + k]["l"] += jump * k / 4
    return out


DAILY = [{"t": 0, "o": 1, "h": 2005, "l": 1980, "c": 1990},
         {"t": 1, "o": 1, "h": 2010, "l": 1990, "c": 2000},
         {"t": 2, "o": 1, "h": 2012, "l": 1995, "c": 2001}]


def test_signal_impulse_down():
    s = sources.build_snapshot("XAUUSD", bars(jump=-15), DAILY, "test")
    assert s and not s["stale"]
    kinds = {x["kind"]: x for x in signals.check_signals("XAUUSD", s)}
    assert kinds["impulso_1h"]["direction"] == "bajista"


def test_no_signal_when_calm_or_stale_or_missing():
    calm = sources.build_snapshot("XAUUSD", bars(jump=0), DAILY, "t")
    assert not any(x["kind"] == "impulso_1h" for x in signals.check_signals("XAUUSD", calm))
    stale = sources.build_snapshot("XAUUSD", bars(jump=-15, age_min=600), DAILY, "t")
    assert stale["stale"] and signals.check_signals("XAUUSD", stale) == []
    assert sources.build_snapshot("XAUUSD", [], [], "t") is None
    assert sources.build_snapshot("XAUUSD", bars(10), DAILY, "t") is None


def test_parse_feed_and_dedupe_id():
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>
    <item><title>Riot Platforms sells 8,962 BTC - Reuters</title><link>https://e.com/1</link>
    <pubDate>Thu, 05 Nov 2026 10:00:00 GMT</pubDate><description>&lt;b&gt;x&lt;/b&gt; hola</description></item>
    <item><title>Riot Platforms sells 8,962 BTC - CoinDesk</title><link>https://e.com/2</link></item></channel></rss>"""
    it = sources.parse_feed(rss, "BTC")
    assert len(it) == 2 and it[0]["id"] == it[1]["id"] and it[0]["summary"] == "x hola"


def test_parse_classification_is_robust():
    items = [{"title": "x"}, {"title": "y"}]
    txt = '```json\n[{"i":0,"assets":["BTC","FOO"],"direction":"bajista","severity":9,"confidence":2,"reason":"r"},{"i":7,"assets":["BTC"]},{"i":1,"assets":[]}]\n```'
    out = llm.parse_classification(txt, items)
    assert len(out) == 1 and out[0]["assets"] == ["BTC"] and out[0]["severity"] == 5 and out[0]["confidence"] == 1.0
    assert llm.parse_classification("basura", items) == []
    assert llm.parse_classification("[{rota", items) == []


def test_fallback_classifier():
    items = [
        {"title": "Riot Platforms sells 8,962 BTC to fund data centers", "summary": "", "hint": "BTC", "source": "x", "link": ""},
        {"title": "Cooking recipes for winter", "summary": "", "hint": "BTC", "source": "x", "link": ""},
        {"title": "Stocks tumble as tariffs hit tech", "summary": "", "hint": "MACRO", "source": "x", "link": ""},
    ]
    out = llm.fallback_classify(items)
    by = {o["item"]["title"][:5]: o for o in out}
    assert by["Riot "]["direction"] == "bajista" and by["Riot "]["assets"] == ["BTC"]
    assert by["Stock"]["assets"] == ["NASDAQ", "SP500"]
    assert len(out) == 2


def test_llm_unavailable_without_key():
    config.GEMINI_API_KEY = config.GROQ_API_KEY = config.OPENROUTER_API_KEY = config.CEREBRAS_API_KEY = ""
    config.MISTRAL_API_KEY = config.NVIDIA_API_KEY = ""
    try:
        llm.call({}, "s", "u")
        assert False
    except llm.LLMUnavailable:
        pass


def _keys(monkeypatch, **k):
    for name in ("GEMINI", "GROQ", "OPENROUTER", "CEREBRAS", "MISTRAL", "NVIDIA"):
        monkeypatch.setattr(config, f"{name}_API_KEY", k.get(name.lower(), ""))


def test_llm_failover_chain(monkeypatch):
    """Gemini sin cuota -> pasa a Groq; Gemini descansa y no se vuelve a llamar hasta que pase su espera."""
    _keys(monkeypatch, gemini="g", groq="q", openrouter="o")
    calls = []

    def gem(*a):
        calls.append("gemini")
        raise llm.LLMUnavailable("HTTP 429 (cuota agotada)", 30)

    def groq(*a):
        calls.append("groq")
        return "respuesta groq"
    monkeypatch.setitem(llm._FN, "gemini", gem)
    monkeypatch.setitem(llm._FN, "groq", groq)
    monkeypatch.setitem(llm._FN, "openrouter", lambda *a: calls.append("openrouter") or "no debería usarse")
    st = {}
    assert llm.call(st, "s", "u") == "respuesta groq" and calls == ["gemini", "groq"]
    assert st["llm_last"] == "groq" and "gemini" in st["llm_backoff"]
    calls.clear()
    assert llm.call(st, "s", "u") == "respuesta groq" and calls == ["groq"]  # Gemini en espera
    s = {x["name"]: x for x in llm.status(st)}
    assert s["gemini"]["waiting_min"] >= 29 and s["groq"]["waiting_min"] == 0 and not s["cerebras"]["configured"]
    st["llm_backoff"]["gemini"] = 0  # terminó la espera: vuelve a probar Gemini primero
    calls.clear()
    llm.call(st, "s", "u")
    assert calls[0] == "gemini"


def test_llm_failover_all_down_and_network_errors(monkeypatch):
    import requests
    _keys(monkeypatch, gemini="g", groq="q", cerebras="c")

    def timeout(*a):
        raise requests.ReadTimeout("read timed out")
    monkeypatch.setitem(llm._FN, "gemini", timeout)  # error de red crudo también salta al siguiente
    monkeypatch.setitem(llm._FN, "groq", lambda *a: (_ for _ in ()).throw(llm.LLMUnavailable("HTTP 429", 30)))
    monkeypatch.setitem(llm._FN, "cerebras", lambda *a: "ok cerebras")
    st = {}
    assert llm.call(st, "s", "u") == "ok cerebras" and st["llm_last"] == "cerebras"
    monkeypatch.setitem(llm._FN, "cerebras", lambda *a: (_ for _ in ()).throw(llm.LLMUnavailable("HTTP 500", 10)))
    try:
        llm.call(st, "s", "u")
        assert False
    except llm.LLMUnavailable:
        pass


def test_llm_order_and_compat_parsing(monkeypatch):
    monkeypatch.setattr(config, "LLM_ORDER", "cerebras, groq,basura")
    assert llm.order() == ["cerebras", "groq", "gemini", "mistral", "nvidia", "openrouter"]

    class R:
        status_code = 200
        url = "x"
        def json(self):
            return {"choices": [{"message": {"content": "<think>pienso</think>[{\"i\":0}]"}}]}
    _keys(monkeypatch, groq="q")
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: R())
    assert llm._chat("groq", "m", "s", "u", 10) == '[{"i":0}]'


def test_cycle_end_to_end_with_fakes(monkeypatch):
    """Ciclo completo sin red: noticia -> clasificación IA caída -> respaldo; señal de precio; archivos JSON."""
    monkeypatch.setattr(config, "DIGEST_ONLY", 0)
    pushed = []
    monkeypatch.setattr(runmod.notify, "push", lambda *a, **k: pushed.append(a[0]) or True)
    now = time.time()
    news = [{"id": "n1", "title": "Riot Platforms sells 8,962 BTC", "link": "https://e.com", "source": "Reuters",
             "ts": now - 600, "summary": "", "hint": "BTC"}]
    monkeypatch.setattr(runmod.sources, "fetch_news", lambda: (news, 1, 1))
    monkeypatch.setattr(runmod.sources, "fetch_calendar", lambda: [])
    monkeypatch.setattr(runmod.sources, "fetch_fear_greed", lambda: {"value": 40, "label": "Fear"})
    snap = sources.build_snapshot("XAUUSD", bars(jump=-15), DAILY, "fake")

    def fake_snapshot(asset):
        if asset == "XAUUSD":
            return snap
        raise RuntimeError("sin datos")
    monkeypatch.setattr(runmod.sources, "snapshot", fake_snapshot)

    # 1er ciclo: bootstrap (marca vistos, no alerta por noticias)
    runmod.main()
    st = json.load(open(os.path.join(config.DATA_DIR, "state.json")))
    assert "n1" in st["seen"]
    alerts = json.load(open(os.path.join(config.DATA_DIR, "alerts.json")))
    assert any(a["kind"] == "impulso_1h" for a in alerts) and not any(a["kind"] == "noticia" for a in alerts)

    # 2º ciclo con noticia nueva y sin clave de IA -> respaldo por reglas
    st["seen"] = {"otra": now}
    st["last"].pop("noticias_fetch", None)
    json.dump(st, open(os.path.join(config.DATA_DIR, "state.json"), "w"))
    runmod.main()
    alerts = json.load(open(os.path.join(config.DATA_DIR, "alerts.json")))
    n = [a for a in alerts if a["kind"] == "noticia"]
    assert n and n[0]["direction"] == "bajista" and n[0]["by"] == "reglas-ia"
    health = json.load(open(os.path.join(config.DATA_DIR, "health.json")))
    assert health["llm"].startswith("respaldo") and health["fails"]["precios"] == 0
    market = json.load(open(os.path.join(config.DATA_DIR, "market.json")))
    assert market["price_status"]["BTC"]["ok"] is False and market["price_status"]["XAUUSD"]["ok"] is True
    assert pushed  # hubo al menos un push


def test_all_prices_failing_counts_as_failure(monkeypatch):
    monkeypatch.setattr(runmod.notify, "push", lambda *a, **k: True)
    monkeypatch.setattr(runmod.sources, "snapshot", lambda a: (_ for _ in ()).throw(RuntimeError("caído")))
    monkeypatch.setattr(runmod.sources, "fetch_news", lambda: ([], 1, 1))
    monkeypatch.setattr(runmod.sources, "fetch_calendar", lambda: [])
    monkeypatch.setattr(runmod.sources, "fetch_fear_greed", lambda: {"value": 1, "label": "x"})
    runmod.main()
    h = json.load(open(os.path.join(config.DATA_DIR, "health.json")))
    assert h["fails"]["precios"] >= 1 and "precios" in h["errors"]


def test_weekend_window_and_mute(monkeypatch):
    monkeypatch.setattr(config, "DIGEST_ONLY", 0)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    ts = lambda y, m, d, h, mi=0: datetime(y, m, d, h, mi, tzinfo=ny).timestamp()
    # nov 2026 (horario estándar): vie 6 17:00 cierra, dom 8 18:00 abre
    assert runmod.market_window(ts(2026, 11, 6, 16, 59))[0] is False
    closed, reopen = runmod.market_window(ts(2026, 11, 6, 17, 0))
    assert closed and reopen == int(ts(2026, 11, 8, 18, 0))
    assert runmod.market_window(ts(2026, 11, 7, 13, 0))[0] is True
    assert runmod.market_window(ts(2026, 11, 8, 17, 59))[0] is True
    assert runmod.market_window(ts(2026, 11, 8, 18, 0))[0] is False
    assert runmod.market_window(ts(2026, 11, 9, 9, 0))[0] is False
    # semana del cambio de hora (mar 2026: 8 de marzo): la reapertura sigue siendo dom 18:00 NY
    assert runmod.market_window(ts(2026, 3, 7, 12))[1] == int(ts(2026, 3, 8, 18, 0))

    pushed = []
    monkeypatch.setattr(runmod.notify, "push", lambda *a, **k: pushed.append(a[0]) or True)
    ctx = runmod.Ctx()
    ctx.closed, ctx.reopen_ts = True, 1
    ctx.emit("XAUUSD", "señal", "bajista", 4, "t", by="ia")
    ctx.emit("NASDAQ,SP500", "señal", "bajista", 4, "t", by="ia")
    ctx.emit("MACRO", "señal", "bajista", 4, "t", by="ia")
    assert pushed == [] and ctx.muted == 3
    assert [a["pushed"] for a in ctx.alerts[:3]] == [0, 0, 0]  # igual queda guardada en la app
    ctx.emit("BTC", "señal", "bajista", 4, "t", by="ia")
    assert len(pushed) == 1 and ctx.muted == 3
    monkeypatch.setattr(config, "WEEKEND_BTC_PUSH", 0)
    ctx.emit("BTC", "señal", "bajista", 4, "t", by="ia")
    assert len(pushed) == 1 and ctx.muted == 4
    ctx.closed = False
    ctx.emit("XAUUSD", "señal", "bajista", 4, "t", by="ia")
    assert len(pushed) == 2


def test_compat_skips_unavailable_models(monkeypatch):
    _keys(monkeypatch, nvidia="n")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm, "_discover_compat", lambda name: ["viejo/modelo", "bueno/modelo"])

    def chat(name, model, *a):
        if model == "viejo/modelo":
            raise FileNotFoundError("404 deprecado")
        return "ok " + model
    monkeypatch.setattr(llm, "_chat", chat)
    st = {}
    assert llm._call_compat("nvidia", st, "s", "u", False, 10) == "ok bueno/modelo"
    assert st["models"]["nvidia"] == "bueno/modelo"  # recuerda el que funcionó


def test_gemini_tries_next_model_on_timeout(monkeypatch):
    import requests
    _keys(monkeypatch, gemini="g")
    monkeypatch.setattr(config, "GEMINI_MODEL", "")
    monkeypatch.setattr(llm, "discover_models", lambda: ["gemini-lento", "gemini-rapido"])

    def gen(model, *a):
        if model == "gemini-lento":
            raise requests.ReadTimeout("timeout")
        return "ok " + model
    monkeypatch.setattr(llm, "_generate", gen)
    st = {}
    assert llm._call_gemini(st, "s", "u", False, 10) == "ok gemini-rapido" and st["model"] == "gemini-rapido"


# ---------------- resumen por killzone ----------------
def _ts_ny(y, m, d, h, mi=0):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime(y, m, d, h, mi, tzinfo=ZoneInfo("America/New_York")).timestamp()


def wedge_1h(brk=True):
    """Cuña descendente (96 velas 4h) + ruptura al alza y reteste, expandida a velas 1h."""
    import math
    b4 = []
    for i in range(96):
        c = 200 - 0.8 * i + (10 - 0.08 * i) * math.sin(2 * math.pi * i / 12)
        b4.append(c)
    if brk:
        for j, i in enumerate(range(96, 108)):
            b4.append(210 - 0.88 * i + (6 if j < 6 else 6 - (j - 5) * 1.0))
    out = []
    for i, c in enumerate(b4):
        for k in range(4):
            out.append({"t": i * 14400 + k * 3600, "o": c, "h": c + 0.3, "l": c - 0.3, "c": c})
    return out


def _digest_ctx(monkeypatch, ts):
    monkeypatch.setattr(runmod.sources, "structure_candles", lambda a: wedge_1h())
    pushed = []
    monkeypatch.setattr(runmod.notify, "push", lambda title, msg, **k: pushed.append((title, msg)) or True)
    monkeypatch.setattr(config, "DIGEST_ONLY", 1)
    ctx = runmod.Ctx()
    ctx.now = ts
    ctx.st["last_digest"] = None
    ctx.closed = runmod.market_window(ts)[0]
    ctx.market["snapshots"] = {"XAUUSD": sources.build_snapshot("XAUUSD", bars(jump=-15), DAILY, "t")}
    return ctx, pushed


def test_chart_levels_sessions_and_fvg():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    start = datetime(2026, 11, 9, 0, 0, tzinfo=ZoneInfo("America/New_York")).timestamp()  # lun 00:00 NY
    intra = [{"t": start + i * 900, "o": 100.0, "h": 100.5, "l": 99.5, "c": 100.0} for i in range(200)]
    intra[85]["h"] = 103.0   # Asia del lunes (no es la última)
    intra[180]["h"] = 105.0  # Asia del martes
    for i in range(191, 200):  # salto alcista que deja un hueco sin rellenar 100.5-101.5
        intra[i].update(o=102.0, h=102.5, l=101.5, c=102.0)
    lv = sources.chart_levels(intra)
    assert lv["asia_h"] == 105.0 and lv["asia_l"] == 99.5 and lv["h24"] == 105.0 and lv["l24"] == 99.5
    assert lv["fvg"] == "alcista" and lv["fvg_lo"] == 100.5 and lv["fvg_hi"] == 101.5


def test_digest_once_per_killzone(monkeypatch):
    ctx, pushed = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 10, 2, 15))  # mar 02:15 NY -> Londres
    monkeypatch.setattr(runmod.llm, "digest", lambda st, c: "NOTICIAS\n• x")
    runmod.digest_job(ctx)
    assert len(pushed) == 1 and pushed[0][0].startswith("🇬🇧 Londres (05:00–08:00)")
    assert ctx.alerts[0]["kind"] == "briefing" and ctx.alerts[0]["pushed"] == 1
    ctx.now += 600
    runmod.digest_job(ctx)  # mismo slot: no repite
    assert len(pushed) == 1
    ctx.now = _ts_ny(2026, 11, 10, 3, 0)  # hora sin killzone próxima
    runmod.digest_job(ctx)
    assert len(pushed) == 1


def test_digest_skips_closed_market_and_runs_sunday_open(monkeypatch):
    monkeypatch.setattr(runmod.llm, "digest", lambda st, c: "ok")
    ctx, pushed = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 13, 19, 10))  # vie 19:10 NY: cerrado
    runmod.digest_job(ctx)
    assert pushed == []
    ctx, pushed = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 15, 18, 15))  # dom 18:15 NY: antes de Tokio
    runmod.digest_job(ctx)
    assert len(pushed) == 1 and pushed[0][0].startswith("🌏 Asia (21:00–02:00)")


def test_digest_fallback_when_ia_down(monkeypatch):
    ctx, pushed = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 11, 7, 44))
    monkeypatch.setattr(runmod.llm, "digest", lambda st, c: (_ for _ in ()).throw(runmod.llm.LLMUnavailable("x")))
    runmod.digest_job(ctx)
    assert pushed == []  # aún no empieza la ventana de envío
    ctx.now = _ts_ny(2026, 11, 11, 7, 45)
    runmod.digest_job(ctx)
    assert len(pushed) == 1 and "Sin prioridad operativa" in pushed[0][1] and pushed[0][0].startswith("🇺🇸 Nueva York (09:00–13:00)")


def test_digest_only_mutes_individual_alerts(monkeypatch):
    ctx, pushed = _digest_ctx(monkeypatch, time.time())
    ctx.closed = False
    monkeypatch.setattr(config, "NEWS_PUSH", 0)
    ctx.emit("BTC", "noticia", "bajista", 5, "Riot vende BTC", "motivo\nConfianza 90%", by="ia")
    assert pushed == [] and ctx.alerts[0]["pushed"] == 0
    assert "Riot vende BTC" in runmod.digest_context(ctx, "hdr") and "XAUUSD" in runmod.digest_context(ctx, "hdr")


def test_digest_only_news_push_exception(monkeypatch):
    ctx, pushed = _digest_ctx(monkeypatch, time.time())
    ctx.closed = False
    ctx.emit("NASDAQ,SP500", "noticia", "bajista", 5, "Nvidia CEO", "motivo", evidence={"document_sha256":"test", "claim_status":"confirmada"}, ts=ctx.now - 600)
    assert len(pushed) == 1 and ctx.alerts[0]["pushed"] == 1
    ctx.emit("NASDAQ", "noticia", "bajista", 3, "menor", "m", evidence={"document_sha256":"test", "claim_status":"confirmada"})           # bajo el umbral
    ctx.emit("NASDAQ", "señal", "bajista", 5, "señal", "m", by="reglas")          # no es noticia
    assert len(pushed) == 1
    ctx.closed = True                                                              # mercado cerrado: también avisa
    ctx.emit("NASDAQ", "noticia", "bajista", 5, "cerrado", "m", evidence={"document_sha256":"test", "claim_status":"confirmada"}, ts=ctx.now - 600)
    assert len(pushed) == 2


def test_news_push_only_if_happened_within_2h(monkeypatch):
    ctx, pushed = _digest_ctx(monkeypatch, time.time())
    ctx.closed = False
    ctx.emit("BTC", "noticia", "bajista", 5, "vieja", "m", evidence={"document_sha256":"test", "claim_status":"confirmada"}, ts=ctx.now - 3 * 3600)               # publicada hace 3 h
    ctx.emit("BTC", "noticia", "bajista", 5, "sin fecha", "m", evidence={"document_sha256":"test", "claim_status":"confirmada"}, ts=ctx.now, dated=False)         # fecha ficticia
    ctx.emit("BTC", "noticia", "bajista", 5, "pasó en la mañana", "m", evidence={"document_sha256":"test", "claim_status":"confirmada"}, ts=ctx.now - 300, fresh=False)  # IA: hecho anterior
    ctx.emit("BTC", "noticia", "bajista", 5, "sin ts", "m", evidence={"document_sha256":"test", "claim_status":"confirmada"})
    assert pushed == [] and all(a["pushed"] == 0 for a in ctx.alerts[:4])                                    # se guardan, sin push
    ctx.emit("BTC", "noticia", "bajista", 5, "fresca", "m", evidence={"document_sha256":"test", "claim_status":"confirmada"}, ts=ctx.now - 90 * 60)
    assert len(pushed) == 1


def test_structure_wedge_breakout_retest_and_levels():
    from agent import structure
    r = structure.analyze(structure.resample(wedge_1h()))
    assert r["bias"] == "alcista" and "rota al alza" in r["pattern"] and "reteste" in r["pattern"]
    assert r["line"] and r["wedge_target"] and r["res"]
    r = structure.analyze(structure.resample(wedge_1h(brk=False)))
    assert r["bias"] == "neutral" and "sin romper" in r["pattern"]
    assert structure.analyze(structure.resample(wedge_1h()[:80])) is None  # pocos datos


def test_news_technical_confluence():
    from agent import structure
    news = [{"asset": "XAUUSD", "direction": "bajista", "severity": 4}, {"asset": "BTC", "direction": "alcista", "severity": 5}]
    assert structure.news_bias(news, "XAUUSD") == ("bajista", -4)
    assert structure.confluence("alcista", "bajista") == ("en conflicto", "neutral")
    assert structure.confluence("alcista", "alcista") == ("a favor", "alcista")
    assert structure.confluence("alcista", "neutral") == ("solo técnica", "alcista")
    assert structure.confluence("neutral", "bajista") == ("solo noticias", "bajista")
    assert structure.confluence("neutral", "neutral") == ("sin señal", "neutral")


def test_digest_context_and_fallback_combine_structure_and_news(monkeypatch):
    ctx, _ = _digest_ctx(monkeypatch, time.time())
    ctx.closed = False
    runmod.structure_job(ctx)
    assert ctx.market["structure"]  # al menos un activo con estructura (datos sintéticos para todos)
    ctx.alerts.insert(0, {"ts": int(ctx.now), "asset": "XAUUSD", "kind": "noticia", "direction": "bajista",
                          "severity": 4, "title": "Fed hawkish", "body": "r\nConf", "link": "", "source": "x",
                          "pushed": 0, "by": "ia"})
    txt = runmod.digest_context(ctx, "hdr")
    assert "ESTRUCTURA 4h: tendencia" in txt and "cuña descendente rota al alza" in txt
    assert "técnica alcista + noticias bajista (neto -4) => en conflicto; sesgo final neutral" in txt
    fb = runmod.fallback_digest(ctx)
    assert "en conflicto" in fb and "esperar confirmación" in fb


def test_structure_job_tolerates_missing_data(monkeypatch):
    ctx, _ = _digest_ctx(monkeypatch, time.time())
    monkeypatch.setattr(runmod.sources, "structure_candles", lambda a: (_ for _ in ()).throw(RuntimeError("sin datos")))
    runmod.structure_job(ctx)
    assert ctx.market["structure"] == {}
    assert "ESTRUCTURA 4h: no disponible" in runmod.digest_context(ctx, "hdr")


# ---------------- aciertos (scorecard) ----------------
def _rec(d="alcista", hz=4, entry=100.0, risk=2.0):
    sgn = 1 if d == "alcista" else -1
    return {"id": "X-1", "ts": 1000, "asset": "XAUUSD", "dir": d, "label": "a favor", "slot": "Londres",
            "entry": entry, "risk": risk, "sl": entry - sgn * risk, "tp": entry + sgn * 2 * risk, "rr": 2.0,
            "basis": "ATR", "bar_ts": 1000 - 900, "hz": hz}


def _fwd(highs_lows, start=1000):
    return [{"t": start + i * 900, "o": 100, "h": h, "l": l, "c": (h + l) / 2} for i, (h, l) in enumerate(highs_lows)]


def test_score_horizon():
    from agent import scorecard
    assert scorecard.horizon_h(19, 0) == 5 and scorecard.horizon_h(1, 5) == 4 and scorecard.horizon_h(6, 10) == 4


def test_plan_ratio_levels_and_fallback():
    from agent import scorecard as sc
    # largo: nivel 94 -> SL = 94 - 0.25*2 = 93.5 (dist 6.5 = 3.25 ATR, dentro de 1.5-8); TP = 100 + 2*6.5
    p = sc.plan("alcista", 100.0, 2.0, [94.0, 99.5, 120.0])  # 99.5 queda a <1.5 ATR: se salta
    assert p["basis"] == "nivel" and p["sl"] == 93.5 and p["tp"] == 113.0 and p["risk"] == 6.5
    p = sc.plan("bajista", 100.0, 2.0, [106.0])
    assert p["sl"] == 106.5 and p["tp"] == 87.0
    p = sc.plan("alcista", 100.0, 2.0, [60.0])             # nivel demasiado lejos -> 4 ATR
    assert p["basis"] == "ATR" and p["sl"] == 92.0 and p["tp"] == 116.0
    p = sc.plan("alcista", 100.0, 2.0, [])
    assert p["basis"] == "ATR" and (p["tp"] - p["entry"]) == 2 * (p["entry"] - p["sl"])
    assert sc.plan("neutral", 100.0, 2.0) is None and sc.plan("alcista", 100.0, 0) is None


def test_score_outcomes():
    from agent import scorecard as sc
    flat = [(100.5, 99.5)] * 16
    tp_up = flat[:5] + [(104.5, 100.0)] + flat[6:]        # largo: llega a TP (104)
    res = sc.evaluate(_rec("alcista"), _fwd(tp_up))
    assert res["outcome"] == "acierto" and res["r"] == 2.0
    assert sc.evaluate(_rec("bajista"), _fwd(tp_up))["outcome"] == "fallo"
    sl_dn = flat[:5] + [(100.0, 97.5)] + flat[6:]         # largo: toca SL (98) antes que TP
    res = sc.evaluate(_rec("alcista"), _fwd(sl_dn))
    assert res["outcome"] == "fallo" and res["r"] == -1.0 and not res["amb"]
    assert sc.evaluate(_rec("bajista"), _fwd(sl_dn))["outcome"] == "sin_movimiento"  # mín. 97.5 no llega al TP (96)
    both = flat[:5] + [(104.5, 97.5)] + flat[6:]          # ambos en la misma vela: conservador = fallo
    res = sc.evaluate(_rec("alcista"), _fwd(both))
    assert res["outcome"] == "fallo" and res["amb"]
    order = flat[:3] + [(100.5, 97.9)] + flat[4:6] + [(104.5, 100.0)] + flat[7:]  # SL primero, luego TP
    assert sc.evaluate(_rec("alcista"), _fwd(order))["outcome"] == "fallo"
    res = sc.evaluate(_rec("alcista"), _fwd(flat))
    assert res["outcome"] == "sin_movimiento" and -1 <= res["r"] <= 2


def test_score_needs_enough_bars_and_ignores_later_bars():
    from agent import scorecard as sc
    assert sc.evaluate(_rec(), _fwd([(100.5, 99.5)] * 3)) is None
    late = _fwd([(100.5, 99.5)] * 16 + [(110.0, 90.0)] * 4)  # velas posteriores al horizonte no cuentan
    assert sc.evaluate(_rec(), late)["outcome"] == "sin_movimiento"


def test_score_add_close_summary_and_periods():
    from agent import scorecard as sc
    s = sc.new()
    pl = sc.plan("alcista", 100.0, 1.0, [])
    assert not sc.add(s, 1000, "BTC", "neutral", "sin señal", "Asia", None, 900, 5)
    assert sc.add(s, 1000, "BTC", "alcista", "a favor", "Asia", pl, 900, 5)
    assert not sc.add(s, 1000, "BTC", "alcista", "a favor", "Asia", pl, 900, 5)  # duplicado
    r = s["open"][0]
    assert not sc.due(r, 1000 + 5 * 3600) and sc.due(r, 1000 + 5 * 3600 + 900)
    sc.close(s, r, {"outcome": "acierto", "r": 2.0}, "2026-11-12")
    assert s["open"] == [] and s["totals"]["ALL"]["a"] == 1 and s["days"]["2026-11-12"]["ALL"]["n"] == 1
    for day, out, rr in (("2026-11-12", "fallo", -1.0), ("2026-11-13", "acierto", 2.0), ("2026-11-23", "fallo", -1.0),
                         ("2026-12-01", "sin_movimiento", 0.5)):
        s["open"].append(dict(r, id=day + out))
        sc.close(s, s["open"][-1], {"outcome": out, "r": rr}, day)
    s["open"].append(dict(r, id="nd"))
    sc.close(s, s["open"][-1], {"outcome": "sin_datos", "r": 0.0}, "2026-12-01")  # no se acumula
    assert s["totals"]["ALL"]["n"] == 5 and "sin_datos" not in str(s["days"])
    per = sc.periods(s["days"], "2026-12-01")
    assert per["day"][0]["k"] == "2026-12-01" and per["day"][0]["hit"] is None and per["day"][0]["s"] == 1
    d12 = next(x for x in per["day"] if x["k"] == "2026-11-12")
    assert (d12["a"], d12["f"], d12["hit"]) == (1, 1, 50.0)
    wk = {x["k"]: x for x in per["week"]}
    assert wk["2026-W46"]["n"] == 3 and wk["2026-W46"]["a"] == 2     # 12 y 13 nov (jue-vie)
    assert wk["2026-W48"]["f"] == 1 and per["week"][0]["k"] == "2026-W49"
    mo = {x["k"]: x for x in per["month"]}
    assert mo["2026-11"]["n"] == 4 and mo["2026-12"]["n"] == 1 and per["month"][0]["k"] == "2026-12"
    assert per["year"][0]["k"] == "2026" and per["year"][0]["n"] == 5
    out = sc.summary(s["totals"])["ALL"]
    assert out["hit"] == round(2 / 4 * 100, 1) and out["small"]
    assert sc.BREAK_EVEN == 33.3


def test_score_migrates_v1():
    from agent import scorecard as sc
    old = {"open": [{"id": "A", "ts": 1, "asset": "XAUUSD", "dir": "bajista", "label": "a favor", "slot": "Asia",
                     "entry": 100.0, "r": 4.0, "bar_ts": 0, "hz": 5}],
           "done": [{"id": "B", "outcome": "acierto"}], "totals": {"ALL": {"n": 1}}}
    m = sc.migrate(old)
    r = m["open"][0]
    assert m["v"] == 2 and m["totals"] == {} and m["legacy"] == old["done"]
    assert (r["sl"], r["tp"], r["risk"], r["rr"]) == (104.0, 92.0, 4.0, 2.0)
    assert sc.migrate(m) is m and sc.migrate({})["v"] == 2


def test_digest_plan_text_records_and_job_resolves(monkeypatch):
    ctx, pushed = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 10, 2, 15))
    seen = {}
    monkeypatch.setattr(runmod.llm, "digest", lambda st, c: seen.setdefault("ctx", c) and "NOTICIAS\n• x")
    runmod.digest_job(ctx)
    op = ctx.score["open"]
    assert len(op) == 1 and op[0]["asset"] == "XAUUSD" and op[0]["slot"] == "Londres" and op[0]["hz"] == 3.75
    rec = op[0]
    assert rec["dir"] in ("alcista", "bajista") and abs(rec["tp"] - rec["entry"]) == 2 * abs(rec["entry"] - rec["sl"])
    assert not seen  # Los campos del aviso no dependen del texto de la IA.
    body = pushed[0][1]                                    # la IA omitió el análisis: se usa el resumen por reglas
    assert "XAUUSD" in body and "SL " not in body and "TP " not in body
    rec["bar_ts"] = rec["ts"] - 900
    d = 1 if rec["dir"] == "alcista" else -1
    px = rec["tp"] + d * 0.1                               # el precio alcanza el TP
    mk = lambda i: ({"t": rec["ts"] + i * 900, "o": px, "h": px, "l": rec["entry"], "c": px} if d > 0 else
                    {"t": rec["ts"] + i * 900, "o": px, "h": rec["entry"], "l": px, "c": px})
    monkeypatch.setattr(runmod.sources, "candles", lambda a: ([mk(i) for i in range(1, 17)], [], "t"))
    runmod.score_job(ctx)
    assert len(ctx.score["open"]) == 1                     # aún no vence
    ctx.now = rec["ts"] + 4 * 3600 + 1000
    runmod.score_job(ctx)
    assert ctx.score["open"] == [] and ctx.score["done"][0]["outcome"] == "acierto"
    assert ctx.score["totals"]["ALL"]["a"] == 1 and ctx.score["days"][runmod._day(rec["ts"])]["ALL"]["a"] == 1
    line = runmod.score_lines(ctx)
    assert "RESULTADO Londres: XAUUSD ✅TP" in line and "hoy 1/1 (100%)" in line and "año 1/1" in line


def test_digest_analysis_requires_named_assets_and_plans_in_their_own_blocks():
    plans = {"XAUUSD": {"entry": 100.0, "sl": 98.0, "tp": 104.0, "rr": 2.0, "dir": "alcista"}}
    expected = {"XAUUSD": "alcista", "BTC": "neutral"}
    line = "entrada 100.00 · SL 98.00 · TP 104.00 (1:2)"
    text = f"**ANÁLISIS**\n🟢 XAUUSD alcista · técnica\n {line}\n⚪ BTC neutral · técnica\n\n**CONTEXTO**\nVIX"
    assert runmod.valid_digest_analysis(text, expected, plans)
    assert not runmod.valid_digest_analysis(text.replace("XAUUSD ", ""), expected, plans)
    assert not runmod.valid_digest_analysis(text.replace("BTC", "XAUUSD"), expected, plans)
    assert not runmod.valid_digest_analysis(text.replace(line, "") + f"\n{line}", expected, plans)
    assert not runmod.valid_digest_analysis(text.replace("SL 98.00", "SL 97.00"), expected, plans)


# ---------------- posicionamiento (COT, funding, DXY/10Y/VIX) ----------------
def _macro(vix=18.0, vix_d=0.0, dxy_d=0.0, y_d=0.0):
    return {"VIX": {"price": vix, "chg_day": vix_d, "chg_5d": 0, "unit": "%", "ts": 1},
            "DXY": {"price": 105.0, "chg_day": dxy_d, "chg_5d": 0, "unit": "%", "ts": 1},
            "US10Y": {"price": 4.4, "chg_day": y_d, "chg_5d": 0, "unit": "pb", "ts": 1}}


def test_regime_and_hints():
    from agent import positioning as P
    assert P.regime(_macro(vix=25)) == "risk-off" and P.regime(_macro(vix=18, vix_d=12)) == "risk-off"
    assert P.regime(_macro(vix=14)) == "risk-on" and P.regime(_macro(vix=18)) == "mixto" and P.regime({}) is None
    h = P.macro_hints(_macro(vix=25, dxy_d=0.5, y_d=7))
    assert h["XAUUSD"][0] == "bajista" and h["EURUSD"][0] == "bajista" and h["NASDAQ"][0] == "bajista"
    assert h["BTC"][0] == "bajista" and "DXY +0.50%" in h["XAUUSD"][1] and "10Y +7pb" in h["XAUUSD"][1]
    h = P.macro_hints(_macro(vix=14, dxy_d=-0.5, y_d=-6))
    assert h["XAUUSD"][0] == "alcista" and h["EURUSD"][0] == "alcista" and h["SP500"][0] == "alcista"
    assert P.macro_hints(_macro())["XAUUSD"][0] == "neutral"
    assert P.macro_line(_macro(y_d=-6)) == "VIX 18 (+0.00%) · DXY 105 (+0.00%) · 10Y 4.4 (-6.0pb)"


def test_macro_snapshot_scales_yield_and_survives_failures(monkeypatch):
    from agent import positioning as P
    def fake(sym, rng, itv):
        if sym == "DX-Y.NYB":
            raise RuntimeError("caído")
        base = 44.0 if sym == "^TNX" else 20.0   # ^TNX en escala x10
        return [{"t": i, "o": 0, "h": 0, "l": 0, "c": base + (0.5 if i == 29 else 0)} for i in range(30)]
    monkeypatch.setattr(P.sources, "yahoo_candles", fake)
    m = P.macro_snapshot()
    assert "DXY" not in m and m["US10Y"]["price"] == 4.45 and m["US10Y"]["chg_day"] == 5.0 and m["US10Y"]["unit"] == "pb"
    assert m["VIX"]["chg_day"] == 2.5


def _cot_rows(code="088691", name="GOLD - COMMODITY EXCHANGE INC.", weeks=30, last_net=None):
    from datetime import date, timedelta
    out = []
    for i in range(weeks):
        d = date(2026, 11, 3) - timedelta(weeks=i)
        net = 1000 * (weeks - i)                      # el neto crece cada semana: la última es el máximo
        if i == 0 and last_net is not None:
            net = last_net
        out.append({"cftc_contract_market_code": code, "market_and_exchange_names": name,
                    "report_date_as_yyyy_mm_dd": d.isoformat() + "T00:00:00.000", "open_interest_all": "100000",
                    "noncomm_positions_long_all": str(60000 + net), "noncomm_positions_short_all": "60000"})
    return out


def test_cot_metrics_percentile_extremes_and_sanity():
    from agent import positioning as P
    r = P.cot_metrics(_cot_rows() + _cot_rows("099741", "EURO FX - CHICAGO MERCANTILE EXCHANGE", last_net=-50000)
                      + _cot_rows("209742", "ALGO DISTINTO", weeks=30))
    g, e = r["assets"]["XAUUSD"], r["assets"]["EURUSD"]
    assert g["date"] == "2026-11-03" and g["net"] == 30000 and g["net_pct_oi"] == 30.0
    assert g["pctile"] == 100 and "largos extremos" in g["read"] and g["d_net"] == 1000 and g["weeks"] == 30
    assert e["pctile"] <= 10 and "cortos extremos" in e["read"]
    assert "NASDAQ" in r["missing"] and "NASDAQ" not in r["assets"]      # nombre no coincide: se descarta
    short = P.cot_metrics(_cot_rows(weeks=10))["assets"]["XAUUSD"]
    assert short["pctile"] is None and short["read"] == ""               # poca historia: sin percentil
    assert P.cot_metrics([{"cftc_contract_market_code": "088691"}])["assets"] == {}  # campos ausentes: sin romper


def test_fetch_cot_query_and_errors(monkeypatch):
    from agent import positioning as P
    seen = {}
    class R:
        def __init__(self, v): self.v = v
        def json(self): return self.v
    def fake_get(url, **kw):
        seen.update(url=url, **kw)
        return R(seen["resp"])
    monkeypatch.setattr(P.sources, "get", fake_get)
    seen["resp"] = _cot_rows()
    assert "XAUUSD" in P.fetch_cot()["assets"]
    assert config.COT_DATASET in seen["url"] and "'088691'" in seen["params"]["$where"]
    seen["resp"] = {"error": True, "message": "dataset no existe"}
    with pytest.raises(RuntimeError, match="inesperada"):
        P.fetch_cot()
    seen["resp"] = []
    with pytest.raises(RuntimeError, match="filas válidas"):
        P.fetch_cot()


def test_deriv_okx_deribit_fallback_and_oi_change(monkeypatch):
    from agent import positioning as P
    class R:
        def __init__(self, v): self.v = v
        def json(self): return self.v
    def okx_get(url, **kw):
        if "funding-rate" in url:
            return R({"code": "0", "data": [{"fundingRate": "0.00035"}]})
        return R({"code": "0", "data": [{"oi": "1", "oiCcy": "9000", "oiUsd": "9500000000"}]})
    monkeypatch.setattr(P.sources, "get", okx_get)
    d = P.fetch_deriv()
    assert d["source"] == "okx" and d["funding_8h"] == 0.00035 and d["oi_usd"] == 9.5e9
    assert "muy alto" in P.deriv_read(d)

    def deribit_only(url, **kw):
        if "okx" in url:
            raise RuntimeError("bloqueado")
        return R({"result": {"funding_8h": -0.0002, "open_interest": 8e9}})
    monkeypatch.setattr(P.sources, "get", deribit_only)
    d = P.fetch_deriv()
    assert d["source"] == "deribit" and "squeeze" in P.deriv_read(d) and "normal" in P.deriv_read({"funding_8h": 0.0001})
    monkeypatch.setattr(P.sources, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("todo caído")))
    with pytest.raises(RuntimeError, match="okx.*deribit"):
        P.fetch_deriv()
    now = 1_000_000
    hist = [[now - 25 * 3600, 8e9], [now - 3600, 9e9]]
    assert P.oi_change_24h(hist, now, 9.2e9) == 15.0 and P.oi_change_24h([[now - 3600, 9e9]], now, 9.2e9) is None


def test_positioning_job_isolated_and_cached(monkeypatch):
    from agent import positioning as P
    ctx = runmod.Ctx()
    runmod.positioning_job(ctx)                              # todo falla (fixture): no lanza, queda registrado
    assert {"macro", "cot", "deriv"} <= set(ctx.market["pos_err"]) and "macro" not in ctx.market
    calls = []
    monkeypatch.setattr(P, "macro_snapshot", lambda: calls.append(1) or _macro(vix=25, dxy_d=0.5))
    monkeypatch.setattr(P, "fetch_cot", lambda: {"assets": {}, "missing": []})
    monkeypatch.setattr(P, "fetch_deriv", lambda: {"funding_8h": 0.0004, "oi_usd": 9e9, "source": "okx"})
    ctx.now += 700                                           # pasó el reintento (600 s) de macro/deriv, no el de COT
    runmod.positioning_job(ctx)
    assert ctx.market["macro"]["regime"] == "risk-off" and ctx.market["deriv"]["read"].startswith("funding muy alto")
    assert "cot" not in ctx.market and "macro" not in ctx.market["pos_err"] and "cot" in ctx.market["pos_err"]
    runmod.positioning_job(ctx)                              # con datos y dentro de los 30 min: no vuelve a pedir
    assert len(calls) == 1
    assert ctx.market["deriv"]["oi_chg_24h"] is None and ctx.market["deriv_hist"][0][1] == 9e9


def test_digest_includes_positioning_and_tags(monkeypatch):
    from agent import positioning as P
    ctx, pushed = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 10, 2, 15))
    ctx.market["macro"] = {"ts": int(ctx.now), "data": _macro(vix=25, dxy_d=0.5, y_d=7), "regime": "risk-off",
                           "hints": P.macro_hints(_macro(vix=25, dxy_d=0.5, y_d=7))}
    ctx.market["cot"] = {"ts": int(ctx.now), "assets": P.cot_metrics(_cot_rows())["assets"], "missing": []}
    ctx.market["deriv"] = {"ts": int(ctx.now), "funding_8h": 0.0004, "oi_usd": 9e9, "oi_chg_24h": 3.1,
                           "read": P.deriv_read({"funding_8h": 0.0004}), "source": "okx"}
    seen = {}
    monkeypatch.setattr(runmod.llm, "digest", lambda st, c: seen.setdefault("c", c) and "ok")
    runmod.digest_job(ctx)
    c = runmod.digest_context(ctx, "Londres")
    assert "CONTEXTO DE POSICIONAMIENTO" in c and "RÉGIMEN risk-off" in c and "COT (informe al 2026-11-03" in c
    assert "XAUUSD: neto +30.0% del OI · p100" in c and "funding +0.040%/8h · OI $9.0B (+3.1% 24h)" in c
    rec = ctx.score["open"][0]
    assert rec["regime"] == "risk-off" and rec["macro"] in ("a favor", "en contra")
    sc = __import__("agent.scorecard", fromlist=["x"])
    sc.close(ctx.score, rec, {"outcome": "acierto", "r": 2.0}, "2026-11-10")
    assert ctx.score["totals"]["regime:risk-off"]["a"] == 1 and ctx.score["totals"][f"macro:{rec['macro']}"]["n"] == 1


def test_fallback_digest_shows_only_notable_context(monkeypatch):
    from agent import positioning as P
    ctx, _ = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 10, 2, 15))
    ctx.market["deriv"] = {"ts": int(ctx.now), "funding_8h": 0.0001, "oi_usd": 9e9, "oi_chg_24h": None,
                           "read": "funding normal", "source": "okx"}
    ctx.market["macro"] = {"ts": int(ctx.now), "data": _macro(vix=18), "regime": "mixto", "hints": P.macro_hints(_macro())}
    assert "CONTEXTO" not in runmod.fallback_digest(ctx)     # nada notable
    ctx.market["macro"] = {"ts": int(ctx.now), "data": _macro(vix=25), "regime": "risk-off", "hints": P.macro_hints(_macro(vix=25))}
    ctx.market["cot"] = {"ts": int(ctx.now), "assets": P.cot_metrics(_cot_rows())["assets"], "missing": []}
    txt = runmod.fallback_digest(ctx)
    assert "CONTEXTO\nRÉGIMEN risk-off" in txt and "largos extremos" in txt
    ctx.now += 13 * 86400                                    # COT viejo (>12 días) y macro viejo: se omiten
    assert "COT" not in runmod.fallback_digest(ctx)


def test_briefing_context_text_has_no_plan_dependency(monkeypatch):
    ctx, _ = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 10, 2, 15))
    assert "XAUUSD" in runmod.context_text(ctx)              # regresión: context_text no usa 'plans'


def test_ungated_news_stays_in_digest_without_push_or_confluence(monkeypatch):
    ctx, pushed = _digest_ctx(monkeypatch, _ts_ny(2026, 11, 10, 2, 15))
    monkeypatch.setattr(config, "NEWS_PUSH", 1)
    for digest_only in (1, 0):
        monkeypatch.setattr(config, "DIGEST_ONLY", digest_only)
        ctx.emit("XAUUSD", "noticia", "bajista", 5, "Unconfirmed headline",
                 ts=ctx.now - 60, push_eligible=False)
    assert pushed == []
    assert len(runmod.digest_news(ctx)) == 2
    assert runmod.confluence_of(ctx, "XAUUSD")[2] == 0


def test_news_polling_uses_last_fetch_not_last_skipped_job(monkeypatch):
    ctx, _ = _digest_ctx(monkeypatch, 10000)
    calls = []
    monkeypatch.setattr(config, "NEWS_EVERY_MIN", 9)
    monkeypatch.setattr(sources, "fetch_news", lambda: (calls.append(ctx.now) or [], 1, 1))
    for ts in (10000, 10300, 10600):
        ctx.now = ts
        runmod.job(ctx, "noticias", lambda: runmod.news_job(ctx))
    assert calls == [10000, 10600]
