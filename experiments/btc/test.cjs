const fs=require('node:fs'),vm=require('node:vm'),a=require('node:assert/strict');
const html=fs.readFileSync(require('node:path').join(__dirname,'../../docs/lab/btc-lab.html'),'utf8');
const ctx={document:{querySelector:()=>({})}};
vm.runInNewContext(html.split('<script>')[1].split('</script>')[0],ctx);
const rows=Array.from({length:25},(_,i)=>[i*300,100,102,98,101,100,10,2]);
const raw={error:[],result:{XXBTZUSD:rows}};
a.equal(ctx.candles(raw,7200).length,24);
a.throws(()=>ctx.candles(raw,8500));
rows[9][0]+=300;
a.throws(()=>ctx.candles(raw,7200));
for(const date of ['2026-12-01','2026-07-01']){
 const start=Date.parse(date+'T00:00:00Z')/1000, i=date.includes('12-')?96:84;
 for(const side of [1,-1]){
 const data=Array.from({length:i+3},(_,j)=>({t:start+j*300,h:102,l:98,c:100,v:10}));
 const peak=side===1?'h':'l', wick=side===1?'l':'h';
 data[i-3][peak]=100+3*side;
 data[i][wick]=100-4*side;
 data[i+1][peak]=100+5*side;data[i+1].c=100+4*side;data[i+1].v=16;
 data[i+2][peak]=100+5*side;data[i+2].c=100+4*side;
 const events=ctx.scan(data);
 a.deepEqual(Array.from(events,e=>e.state),['Detectado','Estructura confirmada','Detectado','Retest confirmado']);
 a.ok(events.every(e=>e.side===side));
 data[i+1][wick]=100-6*side;data[i+1].c=100-5*side;
 a.equal(ctx.scan(data)[1].state,'Invalidado');
 }
}
console.log('Reversión, ruptura, retest e invalidación en ambos sentidos, invierno y verano: OK');
