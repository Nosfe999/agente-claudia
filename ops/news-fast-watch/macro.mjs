// Official macro releases and sanctions: observation only, never publish push.
export const FEEDS={
  cpi:"https://www.bls.gov/feed/cpi.rss",
  nfp:"https://www.bls.gov/feed/empsit.rss",
  bea:"https://apps.bea.gov/rss/rss.xml",
  ofac:"https://ofac.treasury.gov/recent-actions"
};
const MAX_AGE=2*3600000;
function clean(s){return s.replace(/^<!\[CDATA\[([\s\S]*?)\]\]>$/,"$1").replace(/<[^>]*>/g," ").replace(/&amp;/g,"&").replace(/&nbsp;/g," ").replace(/\s+/g," ").trim();}
function field(xml,tag){const m=xml.match(new RegExp("<"+tag+"(?:\\s[^>]*)?>([\\s\\S]*?)</"+tag+">","i"));return m?clean(m[1].trim()):"";}
export function macroCandidates(xml,source,now){
 if(!/<rss\b/i.test(xml)||!/<channel\b/i.test(xml))throw Error("unsupported RSS");
 const out=[],seen=new Set();
 const items=[...xml.matchAll(/<item(?:\s[^>]*)?>([\s\S]*?)<\/item>/gi)];
 if(!items.length)throw Error("RSS contains no recognized items");
 for(const [,item] of items){
   const raw=field(item,"pubDate");
   // No date-only, missing timezone, or inferred publication timestamps.
   if(!/\d{1,2}:\d{2}:\d{2}\s+(?:GMT|UTC|[+-]\d{4})$/i.test(raw))continue;
   const ts=Date.parse(raw);
   if(!Number.isFinite(ts)||ts>now||now-ts>MAX_AGE)continue;
   let u;try{u=new URL(field(item,"link"));}catch{continue;}
   if(u.protocol!=="https:"||u.username||u.password||u.port)continue;
   const title=field(item,"title");
   let kind=null;
   if(source==="cpi"&&u.hostname==="www.bls.gov"&&/^\/news\.release\/(?:archives\/cpi_\d{8}\.htm|cpi\.nr0\.htm)$/.test(u.pathname)&&/consumer price index/i.test(title))kind="CPI";
   if(source==="nfp"&&u.hostname==="www.bls.gov"&&/^\/news\.release\/(?:archives\/empsit_\d{8}\.htm|empsit\.nr0\.htm)$/.test(u.pathname)&&/employment situation/i.test(title))kind="NFP";
   if(source==="bea"&&u.hostname==="www.bea.gov"&&/^\/news\/\d{4}\//.test(u.pathname)){
     if(/personal income and outlays/i.test(title))kind="PCE";
     else if(/^(?:gross domestic product|GDP\b)/i.test(title)&&!/\b(?:county|state|territor|industry|industries alone)\b/i.test(title))kind="GDP";
   }
   if(!kind)continue;
   const url=u.origin+u.pathname,key=kind+":"+ts+":"+url;
   if(seen.has(key))continue;
   seen.add(key);out.push({kind,ts,url,title:title.slice(0,200),key});
 }
 return out.sort((a,b)=>b.ts-a.ts).slice(0,2);
}
export function ofacCandidates(html){
 const out=new Map();
 for(const m of html.matchAll(/<a\b[^>]*\bhref\s*=\s*["'](\/recent-actions\/(\d{8}[a-z]?))["'][^>]*>([\s\S]*?)<\/a>/gi)){
   const title=clean(m[3]);
   if(title)out.set(m[1],{url:"https://ofac.treasury.gov"+m[1],dateId:m[2],title:title.slice(0,200)});
 }
 if(!out.size)throw Error("no recognized OFAC actions");
 return [...out.values()].slice(0,10);
}
export async function observeMacro(source,env,read,now=Date.now(),logger=console){
 const started=Date.now();
 const body=await read(FEEDS[source],500000);
 if(source==="ofac"){
   const rows=ofacCandidates(body);
   // Date-only records are context; never assert publication age or new event.
   logger.log(JSON.stringify({event:"official_context_tick",source,records:rows.length,latest:rows.slice(0,3),publicationTimeVerified:false,active:false,elapsedMs:Date.now()-started}));
   return;
 }
 const rows=macroCandidates(body,source,now);
 for(const row of rows){
   const key="macro-observed:"+row.key;
   if(await env.NEWS_STATE.get(key))continue;
   // RSS title and date alone are not proof of an economic surprise.
   logger.log(JSON.stringify({event:"macro_candidate_observed",source,kind:row.kind,url:row.url,title:row.title,publicationAgeSeconds:Math.round((now-row.ts)/1000),impactVerified:false,active:false}));
   await env.NEWS_STATE.put(key,String(now),{expirationTtl:86400});
 }
 logger.log(JSON.stringify({event:"macro_tick",source,candidates:rows.length,active:false,elapsedMs:Date.now()-started}));
}
