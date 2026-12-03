// Prospective paired observation. Both arms consume the same first opportunity.
const Study = (() => {
  const version = 'sweep-m5-v1';
  const day = ts => new Intl.DateTimeFormat('en-CA', {timeZone:'America/Asuncion',
    year:'numeric', month:'2-digit', day:'2-digit'}).format(ts * 1000);
  function capture(rows, alert, form, now) {
    if (alert?.decision?.version !== version || !(alert.ntfy_accepted_ts <= now && alert.ntfy_accepted_ts > 0)
        || !(alert.study_start <= now && now < alert.study_end) || !['lon','ny'].includes(alert.decision.session))
      throw Error('Falta un resumen vigente para Londres o Nueva York.');
    if (rows.some(r => r.version === version && day(r.ts) === day(now)))
      throw Error('La primera oportunidad de hoy ya quedó registrada.');
    const {entry, stop, cost, symbol, side} = form;
    const risk = (entry - stop) * side;
    const decision = alert.decision.rows.find(r => r.symbol === symbol);
    if (!decision || ![1,-1].includes(side) || ![entry,stop,cost].every(Number.isFinite)
        || Math.min(entry,stop) <= 0 || risk <= 0 || cost < 0)
      throw Error('Revisá entrada, stop y costo total en unidades de precio.');
    return {version, ts:now, symbol, side, entry, stop, cost, risk, target:entry + side * 3 * risk,
      evidence:decision.evidence, session:alert.decision.session, deadline:alert.study_end,
      digest:alert.session_key, decision_ts:alert.ntfy_accepted_ts,
      allowed:decision.priority && decision.direction === (side === 1 ? 'alcista' : 'bajista')};
  }
  function close(row, outcome, exit, now) {
    if (row.outcome || now <= row.ts || !['TP','SL','vencido'].includes(outcome)
        || !Number.isFinite(exit) || exit <= 0 || (outcome === 'vencido' && now < row.deadline))
      throw Error('Revisá resultado, hora y precio de salida.');
    return {...row, outcome, exit, closed:now, net:((exit-row.entry)*row.side-row.cost)/row.risk};
  }
  function stats(rows) {
    const done = rows.filter(r => r.version === version && r.outcome).sort((a,b)=>a.ts-b.ts);
    const arm = trades => {
      let equity=0, peak=0, dd=0;
      for (const r of trades) {equity+=r.net; peak=Math.max(peak,equity); dd=Math.max(dd,peak-equity);}
      return {n:trades.length, expectancy:trades.length?equity/trades.length:null, dd,
        tp:trades.filter(r=>r.outcome==='TP').length, sl:trades.filter(r=>r.outcome==='SL').length,
        expired:trades.filter(r=>r.outcome==='vencido').length};
    };
    return {base:arm(done), filtered:arm(done.filter(r=>r.allowed)),
      avoided:done.filter(r=>!r.allowed && r.net<0).length, missed:done.filter(r=>!r.allowed && r.net>0).length,
      pairedDelta:done.length?done.reduce((s,r)=>s+(r.allowed?0:-r.net),0)/done.length:null};
  }
  return {version,capture,close,stats};
})();
if (typeof module !== 'undefined') module.exports=Study;
