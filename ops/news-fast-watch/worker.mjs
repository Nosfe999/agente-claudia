import {observeMacro} from "./macro.mjs";
// Independent pilot: verified Fed rate changes and ECB rate changes in observation mode.
const FEED = "https://www.federalreserve.gov/feeds/press_all.xml";
const ECB_FEED = "https://www.ecb.europa.eu/rss/press.html";
const MAX_AGE = 120 * 60 * 1000;
const PATH = /^\/newsevents\/pressreleases\/monetary(\d{8})[a-z]\.htm$/;
const IMPACT = {
  lower: "Si sorprende al mercado: USD podría debilitarse; oro y EUR/USD podrían subir. BTC, NASDAQ y SP500 dependen del apetito por riesgo.",
  raise: "Si sorprende al mercado: USD podría fortalecerse; oro y EUR/USD podrían caer. BTC, NASDAQ y SP500 podrían sufrir presión."
};
// A future cutover is opt-in and keyed to publication time, not runner time.
export function fedOwner(env, publishedMs) {
  const raw=env.FED_CUTOVER_UTC || "";
  const cutoff= /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(raw) ? Date.parse(raw) : NaN;
  if(Number.isFinite(cutoff) && new Date(cutoff).toISOString().replace(".000Z","Z")!==raw)return "github";
  return Number.isFinite(cutoff) && publishedMs >= cutoff ? "cloudflare" : "github";
}
function field(xml, tag) {
  const m = xml.match(new RegExp("<"+tag+"(?:\\s[^>]*)?>([\\s\\S]*?)</"+tag+">","i"));
  return m ? m[1].trim().replace(/^<!\[CDATA\[([\s\S]*?)\]\]>$/, "$1") : "";
}
export function candidates(xml, now, source="fed") {
  const out = [];
  const seen = new Set();
  for (const m of xml.matchAll(/<item(?:\s[^>]*)?>([\s\S]*?)<\/item>/gi)) {
    const date = field(m[1], "pubDate");
    const ts = Date.parse(date);
    if (!date || !Number.isFinite(ts) || ts > now || now-ts > MAX_AGE) continue;
    let u;
    try { u = new URL(field(m[1], "link")); } catch { continue; }
    const ecb = source==="ecb";
    const p = ecb ? /^\/press\/pr\/date\/(\d{4})\/html\/ecb\.mp(\d{6})~[a-f0-9]+\.en\.html$/.exec(u.pathname) : PATH.exec(u.pathname);
    if (u.origin !== (ecb?"https://www.ecb.europa.eu":"https://www.federalreserve.gov") || u.username || u.password || !p) continue;
    const local = new Intl.DateTimeFormat("en-US",{timeZone:ecb?"Europe/Berlin":"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(ts);
    const parts = Object.fromEntries(local.map(x=>[x.type,x.value]));
    const day = parts.year+parts.month+parts.day;
    if(ecb ? (parts.year!==p[1] || day.slice(2)!==p[2]) : day!==p[1]) continue;
    const url = u.origin+u.pathname;
    if (seen.has(url)) continue;
    seen.add(url);
    out.push({url,ts});
  }
  return out.sort((a,b)=>b.ts-a.ts).slice(0,3);
}
export function decision(html, source="fed") {
  const text = html.replace(/<!--[\s\S]*?-->/g," ").replace(/<(script|style|noscript)\b[^>]*>[\s\S]*?<\/\1>/gi," ").replace(/<[^>]*>/g," ").replace(/&nbsp;|&#160;/g," ").replace(/\s+/g," ");
  const pattern = source==="ecb" ? /\bthe governing council (?:today )?decided to (lower|raise) the three key ECB interest rates\b/gi : /\bthe committee decided to (lower|raise) the target range for the federal funds rate\b/gi;
  const matches = new Set([...text.matchAll(pattern)].map(x=>x[1].toLowerCase()));
  return matches.size===1 ? [...matches][0] : null;
}
async function read(url, fetcher, maxBytes) {
  const r = await fetcher(url,{redirect:"manual",signal:AbortSignal.timeout(10000),headers:{"User-Agent":"Claudia news pilot/1.0","Cache-Control":"no-cache"}});
  if (r.status >= 300 && r.status < 400) throw Error("Redirect refused: HTTP "+r.status);
  if (!r.ok) throw Error("HTTP "+r.status);
  const reader=r.body.getReader(), decoder=new TextDecoder();
  let size=0, text="";
  try {
    for (;;) {
      const {done,value}=await reader.read();
      if(done)break;
      size+=value.byteLength;
      if(size>maxBytes)throw Error("response too large");
      text+=decoder.decode(value,{stream:true});
    }
    return text+decoder.decode();
  } finally { await reader.cancel().catch(()=>{}); }
}
export async function tick(env, fetcher=fetch, now=Date.now(), logger=console, source="fed") {
  const active=source==="fed" && env.ALERTS_ENABLED==="true";
  if (!env.NEWS_STATE) throw Error("NEWS_STATE missing");
  if (active&&!env.NTFY_TOPIC) throw Error("NTFY_TOPIC missing");
  const xml=await read(source==="ecb"?ECB_FEED:FEED,fetcher,500000);
  if(!/<rss\b/i.test(xml)||!/<channel\b/i.test(xml))throw Error("unsupported feed");
  const found=candidates(xml,now,source);
  let sent=0,verified=0,failed=0;
  for(const e of found){
    const deliver=active && fedOwner(env,e.ts)==="cloudflare";
    const key=(deliver?"sent:":"observed:")+e.url;
    try{
      if(await env.NEWS_STATE.get(key))continue;
      const d=decision(await read(e.url,fetcher,1000000),source);
      if(!d)continue;
      verified++;
      const title=(source==="ecb"?"BCE: ":"Fed: ")+(d==="lower"?"recorte":"suba")+" de tasa · 5/5";
      if(deliver){
        const headers={"Content-Type":"application/json"};
        if(env.NTFY_TOKEN)headers.Authorization="Bearer "+env.NTFY_TOKEN;
        const res=await fetcher("https://ntfy.sh",{method:"POST",redirect:"manual",headers,signal:AbortSignal.timeout(10000),body:JSON.stringify({topic:env.NTFY_TOPIC,title,message:"BTC · XAUUSD · EURUSD · NASDAQ · SP500\n"+IMPACT[d]+"\nFuente oficial: "+e.url,priority:5,tags:["warning"],click:e.url})});
        if(!res.ok)throw Error("ntfy HTTP "+res.status);
        sent++;
      }
      // Mark only after acceptance; a crash between push and KV write may duplicate.
      await env.NEWS_STATE.put(key,String(now),{expirationTtl:86400});
      logger.log(JSON.stringify({event:deliver?"accepted":"verified_dry_run",source,url:e.url,publicationAgeSeconds:Math.round((Date.now()-e.ts)/1000)}));
    }catch(err){failed++;logger.error(JSON.stringify({event:"candidate_failed",url:e.url,error:String(err.message)}));}
  }
  logger.log(JSON.stringify({event:"news_tick",source,candidates:found.length,verified,sent,failed,active,cutoverConfigured:fedOwner(env,now)==="cloudflare"}));
  if(failed)throw Error("candidate failure; retry on next cron");
  return {verified,sent};
}
// A deliberately armed, expiring test request; separate from market alerts.
export async function deliveryTest(env, fetcher=fetch, now=Date.now(), logger=console) {
  const id=env.DELIVERY_TEST_ID;
  if(!id)return false;
  if(!/^test-[a-zA-Z0-9-]{1,80}$/.test(id))throw Error("Invalid delivery test ID");
  const expires=Number(env.DELIVERY_TEST_EXPIRES_MS);
  if(!Number.isFinite(expires)||now>=expires)return false;
  if(!env.NEWS_STATE||!env.NTFY_TOPIC)throw Error("Delivery test configuration missing");
  const key="delivery-test:"+id;
  if(await env.NEWS_STATE.get(key))return false;
  const headers={"Content-Type":"application/json"};
  if(env.NTFY_TOKEN)headers.Authorization="Bearer "+env.NTFY_TOKEN;
  const res=await fetcher("https://ntfy.sh",{
    method:"POST",redirect:"manual",headers,signal:AbortSignal.timeout(10000),
    body:JSON.stringify({topic:env.NTFY_TOPIC,title:"CLAUDIA | PRUEBA DEL SISTEMA",
      message:"Prueba tecnica Cloudflare → ntfy → Android. No es una noticia ni una señal de trading. ID: "+id,
      priority:3,tags:["information_source"]})
  });
  if(!res.ok)throw Error("Delivery test: ntfy HTTP "+res.status);
  const receipt=await res.json().catch(()=>({}));
  await env.NEWS_STATE.put(key,String(now),{expirationTtl:604800});
  logger.log(JSON.stringify({event:"delivery_test_accepted",testId:id,http:res.status,receiptId:receipt.id||null}));
  return true;
}
export default {async scheduled(_event,env,ctx){
  ctx.waitUntil((async()=>{
    try { await deliveryTest(env); }
    catch(err){ console.error(JSON.stringify({event:"delivery_test_failed",error:String(err.message)})); }
    const now=Date.now();
    const macro=["cpi","nfp","bea"];
    if(Math.floor(now/60000)%5===0)macro.push("ofac");
    const names=["fed","ecb",...macro];
    const tasks=[tick(env,fetch,now,console,"fed"),tick(env,fetch,now,console,"ecb"),
      ...macro.map(source=>observeMacro(source,env,(url,max)=>read(url,fetch,max),now))];
    const results=await Promise.allSettled(tasks);
    results.forEach((r,i)=>{if(r.status==="rejected")console.error(JSON.stringify({event:"source_failed",source:names[i],error:String(r.reason?.message||r.reason)}));});
    if(results.some(r=>r.status==="rejected"))throw Error("One or more source checks failed");
  })());
}};
