import {test} from "node:test";
import assert from "node:assert/strict";
import {candidates,decision,tick,deliveryTest,fedOwner} from "./worker.mjs";
const now=Date.parse("2026-12-11T18:05:00Z");
const url="https://www.federalreserve.gov/newsevents/pressreleases/monetary20261211a.htm";
const feed=(link=url,date="Fri, 11 Dec 2026 18:00:00 GMT")=>'<rss><channel><item><link>'+link+'</link><pubDate>'+date+'</pubDate></item></channel></rss>';
const html="<p>The Committee decided to lower the target range for the federal funds rate.</p>";
const logger={log(){},error(){}};
test("fresh official release only",()=>{
 assert.deepEqual(candidates(feed(),now),[{url,ts:now-300000}]);
 assert.equal(candidates(feed("https://example.org/newsevents/pressreleases/monetary20261211a.htm"),now).length,0);
 assert.equal(candidates(feed(url,"Fri, 11 Dec 2026 14:00:00 GMT"),now).length,0);
 assert.equal(candidates(feed(url,"Fri, 11 Dec 2026 19:00:00 GMT"),now).length,0);
 assert.equal(candidates(feed(url,"Fri, 10 Dec 2026 18:00:00 GMT"),now).length,0);
});
test("document confirmation and ambiguous or script text rejection",()=>{
 assert.equal(decision(html),"lower");
 assert.equal(decision(html.replace("lower","raise")),"raise");
 assert.equal(decision("<script>"+html+"</script>"),null);
 assert.equal(decision(html+html.replace("lower","raise")),null);
 assert.equal(decision("The Committee may lower rates."),null);
});
function setup(active,fail=false){
 const state=new Map(); let posts=0;
 const env={ALERTS_ENABLED:String(active),FED_CUTOVER_UTC:"2026-12-11T17:00:00Z",NTFY_TOPIC:"mock-topic",NEWS_STATE:{get:async k=>state.get(k),put:async(k,v)=>state.set(k,v)}};
 const fetcher=async(u,opts)=>{
  if(u==="https://ntfy.sh"){posts++;assert.equal(opts.method,"POST");return new Response(null,{status:fail&&posts===1?503:200});}
  return new Response(u===url?html:feed());
 };
 return {env,fetcher,state,posts:()=>posts};
}
test("dry run never sends and does not suppress later live event",async()=>{
 const s=setup(false);
 assert.deepEqual(await tick(s.env,s.fetcher,now,logger),{verified:1,sent:0});
 assert.equal(s.posts(),0);
 s.env.ALERTS_ENABLED="true";
 await tick(s.env,s.fetcher,now,logger);
 await tick(s.env,s.fetcher,now,logger);
 assert.equal(s.posts(),1);
});
test("retry on ntfy failure, persist only after acceptance",async()=>{
 const s=setup(true,true);
 await assert.rejects(tick(s.env,s.fetcher,now,logger));
 assert.equal(s.state.size,0);
 await tick(s.env,s.fetcher,now,logger);
 await tick(s.env,s.fetcher,now,logger);
 assert.equal(s.posts(),2);
});

test("Cloudflare-compatible redirect mode rejects redirects without following them",async()=>{
 const s=setup(false);
 let calls=0;
 const redirecting=async(u,opts)=>{
  calls++;
  assert.equal(opts.redirect,"manual");
  return new Response(null,{status:302,headers:{Location:"https://example.org/"}});
 };
 await assert.rejects(tick(s.env,redirecting,now,logger),/Redirect refused: HTTP 302/);
 assert.equal(calls,1);
 assert.equal(s.state.size,0);
});

test("delivery test sends once even when market alerts disabled",async()=>{
 const s=setup(false);
 s.env.DELIVERY_TEST_ID="test-123";
 s.env.DELIVERY_TEST_EXPIRES_MS=String(now+60000);
 assert.equal(await deliveryTest(s.env,s.fetcher,now,logger),true);
 assert.equal(await deliveryTest(s.env,s.fetcher,now,logger),false);
 assert.equal(s.posts(),1);
});
test("delivery test ignores missing or expired requests and retries rejection",async()=>{
 const s=setup(false,true);
 assert.equal(await deliveryTest(s.env,s.fetcher,now,logger),false);
 s.env.DELIVERY_TEST_ID="test-456";
 s.env.DELIVERY_TEST_EXPIRES_MS=String(now);
 assert.equal(await deliveryTest(s.env,s.fetcher,now,logger),false);
 s.env.DELIVERY_TEST_EXPIRES_MS=String(now+60000);
 await assert.rejects(deliveryTest(s.env,s.fetcher,now,logger),/ntfy HTTP 503/);
 assert.equal(s.state.size,0);
 assert.equal(await deliveryTest(s.env,s.fetcher,now,logger),true);
 assert.equal(s.posts(),2);
});

test("Fed ownership is based on publication timestamp; default GitHub",async()=>{
 const s=setup(true);
 delete s.env.FED_CUTOVER_UTC;
 assert.equal(fedOwner(s.env,now),"github");
 await tick(s.env,s.fetcher,now,logger);
 assert.equal(s.posts(),0);
 s.env.FED_CUTOVER_UTC="2026-12-11T18:01:00Z";
 await tick(s.env,s.fetcher,now,logger);
 assert.equal(s.posts(),0);
 s.env.FED_CUTOVER_UTC="2026-12-11T18:00:00Z";
 await tick(s.env,s.fetcher,now,logger);
 assert.equal(s.posts(),1);
});
test("ECB official date, exact decision and observation-only delivery",async()=>{
 const ecb="https://www.ecb.europa.eu/press/pr/date/2026/html/ecb.mp261211~abc123.en.html";
 const document="<p>The Governing Council today decided to raise the three key ECB interest rates.</p>";
 assert.equal(candidates(feed(ecb),now,"ecb").length,1);
 assert.equal(candidates(feed(ecb.replace("261211","261210")),now,"ecb").length,0);
 assert.equal(candidates(feed(ecb),now,"fed").length,0);
 assert.equal(decision(document,"ecb"),"raise");
 assert.equal(decision(document.replace("raise","keep"),"ecb"),null);
 const s=setup(true);
 const fetcher=async(u)=>{assert.notEqual(u,"https://ntfy.sh");return new Response(u===ecb?document:feed(ecb));};
 assert.deepEqual(await tick(s.env,fetcher,now,logger,"ecb"),{verified:1,sent:0});
});

test("macro observation validates source, freshness and publication time",async()=>{
 const {macroCandidates,observeMacro}=await import("./macro.mjs");
 const link="https://www.bls.gov/news.release/cpi.nr0.htm";
 const rss=(u=link,date="Fri, 11 Dec 2026 18:00:00 GMT")=>'<rss><channel><item><title>Consumer Price Index</title><link>'+u+'</link><pubDate>'+date+'</pubDate></item></channel></rss>';
 assert.equal(macroCandidates(rss(),"cpi",now)[0].kind,"CPI");
 assert.equal(macroCandidates(rss(link,"Fri, 11 Dec 2026"),"cpi",now).length,0);
 assert.equal(macroCandidates(rss(link,"Fri, 11 Dec 2026 15:00:00 GMT"),"cpi",now).length,0);
 assert.equal(macroCandidates(rss("https://example.org/news.release/cpi.nr0.htm"),"cpi",now).length,0);
 const s=setup(true),events=[];
 const l={log(x){events.push(JSON.parse(x))}};
 await observeMacro("cpi",s.env,async()=>rss(),now,l);
 await observeMacro("cpi",s.env,async()=>rss(),now,l);
 assert.equal(events.filter(x=>x.event==="macro_candidate_observed").length,1);
 assert.equal(events[0].impactVerified,false);
 assert.equal(s.posts(),0);
});
test("OFAC date-only notices remain documentary context",async()=>{
 const {ofacCandidates,observeMacro}=await import("./macro.mjs");
 const html='<a href="/recent-actions/20261211">Example action</a><a href="https://example.org/recent-actions/20261211">Other</a>';
 assert.equal(ofacCandidates(html).length,1);
 assert.throws(()=>ofacCandidates("<html>Access denied</html>"));
 const s=setup(true),events=[];
 await observeMacro("ofac",s.env,async()=>html,now,{log(x){events.push(JSON.parse(x))}});
 assert.equal(events[0].publicationTimeVerified,false);
 assert.equal(s.state.size,0);
 assert.equal(s.posts(),0);
});
test("BEA and employment release allowlists reject unrelated reports",async()=>{
 const {macroCandidates}=await import("./macro.mjs");
 const rss=(title,link)=>'<rss><channel><item><title>'+title+'</title><link>'+link+'</link><pubDate>Fri, 11 Dec 2026 18:00:00 GMT</pubDate></item></channel></rss>';
 assert.equal(macroCandidates(rss("Employment Situation","https://www.bls.gov/news.release/empsit.nr0.htm"),"nfp",now)[0].kind,"NFP");
 assert.equal(macroCandidates(rss("Personal Income and Outlays","https://www.bea.gov/news/2026/personal-income-and-outlays"),"bea",now)[0].kind,"PCE");
 assert.equal(macroCandidates(rss("GDP by County","https://www.bea.gov/news/2026/gdp-by-county"),"bea",now).length,0);
});
