const {test}=require('node:test');
const assert=require('node:assert/strict');
const s=require('../docs/study');
test('paired first opportunity, costs, daily cap, expiry and version isolation',()=>{
 const now=1800000000, a={decision:{version:s.version,session:'lon',rows:[{symbol:'BTC',priority:false,evidence:'ninguna'}]},
   ntfy_accepted_ts:now-5,study_start:now-1,study_end:now+20,session_key:'lon:test'};
 const f={symbol:'BTC',side:1,entry:100,stop:99,cost:.1};
 const r=s.capture([],a,f,now);
 assert.throws(()=>s.capture([r],a,f,now+1));
 assert.throws(()=>s.close(r,'vencido',100,now+2));
 const loss=s.close(r,'SL',99,now+3);
 const stats=s.stats([loss,{...loss,version:'old'}]);
 assert.equal(stats.base.expectancy,-1.1);assert.equal(stats.base.dd,1.1);
 assert.equal(stats.filtered.n,0);assert.equal(stats.avoided,1);assert.equal(stats.pairedDelta,1.1);
 assert.throws(()=>s.close(loss,'TP',103,now+5));
});
test('historic New York briefing rebuilt from timestamp, session and recorded symbols',()=>{
 const {historicalBrief}=require('../docs/lib');
 const f=require('./fixtures/ny_20261203.json');
 const out=historicalBrief(f,{done:f.original_records});
 assert.match(out,/BTC · Nueva York · bajista/);
 assert.doesNotMatch(out,/entrada|XAUUSD/);
 assert.doesNotMatch(historicalBrief({...f,ts:f.ts+1},{done:f.original_records}),/BTC/);
});
