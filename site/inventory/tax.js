'use strict';
/* Sales, fees and costs for the tax report. Only sums: nothing here talks to a server.
   A ledger row: {t type, d date, o order, i item, n title, s sale, h shipping paid by the
   buyer, x tax the seller collected, f {fee name: cost}, net}. Costs are positive, money
   given back is negative. Buyer names and addresses in eBay's file are never kept. */
const Tax=(()=>{
const r2=n=>Math.round((n+Number.EPSILON)*100)/100,sum=a=>r2(a.reduce((x,y)=>x+y,0));
const num=v=>{const t=String(v??'').trim(),n=parseFloat(t.replace(/[^\d.-]/g,''));return isFinite(n)?(/^\(.*\)$/.test(t)?-Math.abs(n):n):0};
function csv(text){const rows=[];let row=[],cell='',q=false;text=text.replace(/^\uFEFF/,'');
  for(let i=0;i<text.length;i++){const c=text[i];if(q){if(c==='"'){if(text[i+1]==='"'){cell+='"';i++}else q=false}else cell+=c}
    else if(c==='"')q=true;else if(c===','){row.push(cell);cell=''}else if(c==='\n'||c==='\r'){if(c==='\r'&&text[i+1]==='\n')i++;row.push(cell);rows.push(row);row=[];cell=''}else cell+=c}
  if(cell||row.length){row.push(cell);rows.push(row)}return rows}
const pad=n=>String(n).padStart(2,'0');
function day(v){v=String(v||'').trim();const m=v.match(/^(\d{4})-(\d\d)-(\d\d)/);if(m)return m[0];const d=new Date(v.replace(/\b(PST|PDT|EST|EDT|MST|MDT|CST|CDT)\b/,'').trim());return isNaN(d)?'':d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())}
/* eBay's own rate for trading cards without a store, before the sales tax it also counts. */
const estimate=(price,ship)=>{const t=(+price||0)+(+ship||0);return t>0?r2(Math.min(t,7500)*.1325+Math.max(0,t-7500)*.0235+(t>10?.4:.3)):0};
const kind=t=>/promoted|\bad fee|advertis/i.test(t)?'Advertising':/store|subscription/i.test(t)?'Store subscription':/insertion|listing/i.test(t)?'Listing fees':/international/i.test(t)?'International fee':'Other eBay fees';
const feeName=h=>/^final value fee/i.test(h)?'Final value fee':/international/i.test(h)?'International fee':/regulatory/i.test(h)?'Regulatory fee':'Other eBay fees';
/* eBay's Transaction report (Payments, Reports). {rows:{key:row}, skipped:{type:count}} */
function parse(text){
  const all=csv(text),at=all.findIndex(r=>r.some(c=>c.trim()==='Type')&&r.some(c=>c.trim()==='Net amount'));
  if(at<0)throw new Error('That is not an eBay transaction report. It should be a CSV file with Type and Net amount columns.');
  const head=all[at].map(c=>c.trim()),col=n=>head.findIndex(h=>h.toLowerCase()===n.toLowerCase()),C={type:col('Type'),date:col('Transaction creation date'),order:col('Order number'),item:col('Item ID'),title:col('Item title'),s:col('Item subtotal'),h:col('Shipping and handling'),x:col('Seller collected tax'),net:col('Net amount'),desc:col('Description'),ref:col('Reference ID'),tx:col('Transaction ID'),cur:col('Transaction currency'),rate:col('Exchange rate')};
  const fees=head.map((h,i)=>[h,i]).filter(([h])=>/\bfee\b/i.test(h)),out={},skipped={},seen={},list=[];
  for(const r of all.slice(at+1)){
    const g=k=>C[k]<0?'':String(r[C[k]]??'').trim().replace(/^-{1,2}$/,''),type=g('type'),d=day(g('date'));if(!type)continue;
    const T=/^order$/i.test(type)?'Order':/^(refund|claim|payment dispute)$/i.test(type)?'Refund':/^shipping label$/i.test(type)?'Label':/^other fee$/i.test(type)?'Fee':'';
    if(!T||!d){if(!/^(payout|transfer|hold)$/i.test(type)||!d&&T)skipped[type]=(skipped[type]||0)+1;continue}
    const rate=g('cur')&&g('cur')!=='USD'&&num(g('rate'))>0?num(g('rate')):1,net=num(g('net')),sign=T==='Refund'?-1:1,e={t:T,d,o:g('order'),i:g('item').replace(/\D/g,''),n:g('title'),net,hasNet:!!g('net')};
    if(T==='Order'||T==='Refund'){e.s=r2(sign*Math.abs(num(g('s')))*rate);e.h=r2(sign*Math.abs(num(g('h')))*rate);e.x=r2(sign*Math.abs(num(g('x')))*rate);e.f={};
      for(const[h,i]of fees){const v=r2(sign*Math.abs(num(r[i]))*rate);if(v)e.f[feeName(h)]=r2((e.f[feeName(h)]||0)+v)}}
    else{const k=T==='Label'?'Shipping label':kind(g('desc')+' '+g('title'));e.s=e.h=e.x=0;e.f={[k]:r2(-net)}}
    e.k=[T,d,e.o,e.i,g('tx'),g('ref'),net,e.s,g('desc')].join('|');list.push(e)}
  /* One order with several items has a row for the whole order and one for each item. */
  const by={};for(const e of list)if(e.o&&(e.t==='Order'))(by[e.o]??=[]).push(e);
  for(const a of Object.values(by)){const top=a.filter(e=>!e.i),kids=a.filter(e=>e.i);if(top.length!==1||!kids.length)continue;const p=top[0],kf=sum(kids.flatMap(e=>Object.values(e.f)));
    if(Math.abs(sum(kids.map(e=>e.s))-p.s)<.02)p.s=0;if(Math.abs(sum(kids.map(e=>e.h))-p.h)<.02)p.h=0;if(Math.abs(sum(kids.map(e=>e.x))-p.x)<.02)p.x=0;if(kf)p.f={};
    /* Only one side carries the net amount, so check the whole order against it. */
    const real=p.hasNet?p:null;if(real){const made=sum([...kids,p].map(e=>e.s+e.h+e.x))-sum([...kids,p].flatMap(e=>Object.values(e.f)));if(!kids.some(e=>e.hasNet)){const gap=r2(made-p.net);if(Math.abs(gap)>=.01)p.f['Other eBay fees']=r2((p.f['Other eBay fees']||0)+gap);for(const e of[...kids,p])e.done=true}}
    p.part=true}
  for(const e of list){
    /* Whatever the named columns leave out still has to match what eBay paid. */
    if((e.t==='Order'||e.t==='Refund')&&e.hasNet&&!e.done&&!e.part){const gap=r2(e.s+e.h+e.x-sum(Object.values(e.f))-e.net);if(Math.abs(gap)>=.01)e.f['Other eBay fees']=r2((e.f['Other eBay fees']||0)+gap)}
    const k=e.k+'|'+(seen[e.k]=(seen[e.k]||0)+1);delete e.k;delete e.hasNet;delete e.done;delete e.part;for(const q of['o','i','n'])if(!e[q])delete e[q];for(const q of['s','h','x'])if(!e[q])delete e[q];out[k]=e}
  return{rows:out,skipped}}
const itemOf=c=>c.sold&&c.sold.item||((c.url||'').match(/(\d{9,15})/)||[])[1]||(/^ebay-(\d+)$/.exec(c.id||'')||[])[1]||'';
/* Every line of one year: sales first, then costs that belong to no single sale. */
function report(cards,ledger,year){
  const L=Object.entries(ledger||{}).map(([k,e])=>({...e,k})),mine=new Map(cards.filter(c=>c.sold&&itemOf(c)).map(c=>[itemOf(c),c])),lines=[],used=new Set();
  const blank=(d,n)=>({d,n,sale:0,ship:0,tax:0,refund:0,f:{},paid:0,extra:0,from:'',known:true});
  const add=(o,f)=>{for(const[k,v]of Object.entries(f||{}))o.f[k]=r2((o.f[k]||0)+v)};
  const orders=new Map(),items=new Map();
  for(const e of L.filter(e=>e.t==='Order'&&(e.i||e.s||e.h)).sort((a,b)=>a.d.localeCompare(b.d))){
    const c=mine.get(e.i),q=blank(e.d,c?c.name+(c.number?' #'+String(c.number).replace(/^#/,''):''):e.n||'eBay order '+(e.o||''));Object.assign(q,{card:c,key:e.k,order:e.o,item:e.i,cert:c&&c.cert,from:'eBay report',sale:e.s||0,ship:e.h||0,tax:e.x||0});add(q,e.f);
    const paid=c?c.paid:e.paid;q.known=paid!=null;q.paid=paid||0;q.extra=(c?c.extra:e.extra)||0;if(c&&used.has(c.id)){q.known=true;q.paid=q.extra=0}if(c)used.add(c.id);
    lines.push(q);if(e.o&&!orders.has(e.o))orders.set(e.o,q);if(e.i)items.set(e.i,q)}
  for(const c of cards)if(c.sold&&!used.has(c.id)){const s=c.sold,q=blank(s.date,c.name+(c.number?' #'+String(c.number).replace(/^#/,''):''));Object.assign(q,{card:c,item:itemOf(c),cert:c.cert,from:s.est?'Estimate':'You',sale:+s.price||0,ship:+s.ship||0,known:c.paid!=null,paid:c.paid||0,extra:c.extra||0});add(q,{'Final value fee':+s.fee||0,'Advertising':+s.ad||0,'Shipping label':+s.label||0});lines.push(q)}
  const costs=[];
  for(const e of L){if(e.t==='Order'&&(e.i||e.s||e.h))continue;
    if(e.t==='Cost'){costs.push({...blank(e.d,e.n||e.kind),f:{[e.kind]:e.a},from:'You',key:e.k,cost:true});continue}
    const q=e.o&&orders.get(e.o)||e.i&&items.get(e.i),same=q&&q.d.slice(0,4)===e.d.slice(0,4),to=same?q:{...blank(e.d,(e.t==='Refund'?'Refund: ':'')+(e.n||q&&q.n||Object.keys(e.f||{})[0]||e.t)),order:e.o,item:e.i,from:'eBay report',cost:true};
    add(to,e.f);if(e.t==='Refund'){to.refund=r2(to.refund-(e.s||0)-(e.h||0));to.tax=r2(to.tax+(e.x||0))}if(!same)costs.push(to)}
  const rows=[...lines,...costs].filter(q=>q.d&&q.d.startsWith(String(year))).sort((a,b)=>a.d.localeCompare(b.d));
  for(const q of rows){if(!q.paid&&q.refund&&q.refund>=q.sale)q.known=true;   /* sent back, so no card was used up */
    q.fees=sum(Object.values(q.f));q.profit=r2(q.sale+q.ship-q.refund-q.fees-q.paid-q.extra)}
  const names=[...new Set(rows.flatMap(q=>Object.keys(q.f).filter(k=>q.f[k])))],first=['Final value fee','Regulatory fee','International fee','Advertising','Listing fees','Store subscription','Other eBay fees','Shipping label'],rank=n=>first.indexOf(n)<0?99:first.indexOf(n);names.sort((a,b)=>rank(a)-rank(b)||a.localeCompare(b));
  const t={sale:sum(rows.map(q=>q.sale)),ship:sum(rows.map(q=>q.ship)),refund:sum(rows.map(q=>q.refund)),tax:sum(rows.map(q=>q.tax)),fees:sum(rows.map(q=>q.fees)),paid:sum(rows.map(q=>q.paid)),extra:sum(rows.map(q=>q.extra)),profit:sum(rows.map(q=>q.profit)),f:Object.fromEntries(names.map(n=>[n,sum(rows.map(q=>q.f[n]||0))]))};
  return{rows,names,t,sales:rows.filter(q=>!q.cost).length,unknown:rows.filter(q=>!q.known).length,guess:rows.filter(q=>q.from==='Estimate').length}}
function sheet(R){
  const q=v=>{v=String(v??'');if(/^[=+\-@]/.test(v)&&!/^-?\d+(\.\d+)?$/.test(v))v="'"+v;return'"'+v.replace(/"/g,'""')+'"'},m=n=>n?n.toFixed(2):'0.00';
  const head=['Date','Item','eBay item','Order','Cert','Sale price','Shipping charged to buyer','Refunds',...R.names,'All fees and selling costs','Card cost','Grading and other card costs','Profit','Sales tax you collected (not in profit)','Figures from','Needs attention'];
  const row=(q1,a)=>[a.d,a.n,a.item?"'"+a.item:'',a.order,a.cert?"'"+a.cert:'',m(a.sale),m(a.ship),m(a.refund),...R.names.map(n=>m(a.f[n]||0)),m(a.fees),a.known===false?'':m(a.paid),m(a.extra),m(a.profit),m(a.tax),a.from,[a.known===false?'What you paid is missing, so profit is too high':'',a.from==='Estimate'?'Price and fees are estimates':''].filter(Boolean).join('. ')];
  return[head,...R.rows.map(a=>row(0,a)),row(0,{...R.t,d:'Total',n:R.sales+' sales',from:''})].map(r=>r.map(q).join(',')).join('\n')}
return{parse,report,sheet,estimate,itemOf,day,sum,r2}})();
if(typeof module!=='undefined')module.exports=Tax;
