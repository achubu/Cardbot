'use strict';
{
const $=i=>document.getElementById(i),usd=(n,s)=>(n<0?'-':s&&n>0?'+':'')+'$'+Math.abs(n).toLocaleString('en-US',{minimumFractionDigits:Math.abs(n)<1000?2:0,maximumFractionDigits:Math.abs(n)<1000?2:0});
const el=(t,x,c)=>{const e=document.createElement(t);if(x!=null)e.textContent=x;if(c)e.className=c;return e};
const F=['name','set','number','year','grader','grade','variety','lang','cert','paid','manual','ask'];
let db,downloads,prices=[],byKey=new Map(),byCard=new Map(),extra=new Map(),cards=[],loaded=false,cur=null,queue=[],undo=null;
const say=(t,b)=>{const s=$('status');s.replaceChildren();s.hidden=!t;if(t){s.append(el('span',t));if(b){const x=el('button',b[0]);x.style.marginInlineStart='12px';x.onclick=b[1];s.append(x)}}};

/* ---- matching a card to recorded sales ---- */
const flat=s=>String(s||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/'s\b/g,'');
const tok=s=>flat(s).match(/[a-z0-9]+/g)||[];
const LANG=['japanese','chinese','korean'];
const HARD=['1st','shadowless','reverse','alt','manga','parallel','center','stamped','signature','gold','serialized','winner','championship','staff','prerelease','error','treasure'];
const DULL=new Set(['pokemon','card','game','tcg','the','of','and','en','english','holo','a','trading','cards']);
const SAME={first:'1st',alternate:'alt',aa:'alt',jpn:'japanese',jp:'japanese',stamp:'stamped',rev:'reverse'};
const norm=a=>a.map(w=>SAME[w]||w);
const key=p=>p.t+'|'+p.g+'|'+p.r;
const prep=p=>{const t=norm(tok(p.t)),m=p.t.match(/#\s*([a-z0-9]+)/i);p.w=new Set(t);p.c=flat(p.t).replace(/[^a-z0-9]/g,'');p.no=m?m[1].toLowerCase().replace(/^0+(?=.)/,''):'';p.y=+(p.t.match(/\b(19|20)\d\d\b/)||[0])[0]};
function find(c){
  const no=flat(c.number).split('/')[0].replace(/[^a-z0-9]/g,'').replace(/^0+(?=.)/,''),code=/[a-z]/.test(no)&&/\d/.test(no);
  const nm=norm(tok(c.name)).filter(w=>!DULL.has(w)),st=norm(tok(c.set)).filter(w=>!DULL.has(w)&&!/^\d+$/.test(w));
  const mine=new Set(norm(tok(c.name+' '+c.set+' '+c.variety+' '+c.lang)));
  const g=String(+c.grade),half=g==='9.5',out=[];
  if(!nm.length||c.grader==='Raw'||!+c.grade)return out;
  for(const p of prices){
    if(p.r!==g||(!half&&p.g!==c.grader))continue;
    if(p.w.has('pristine')!==!!c.pristine)continue;
    if(no&&(code?!p.c.includes(no):p.no!==no))continue;
    if(+c.year&&p.y&&Math.abs(p.y-c.year)>1)continue;
    if(LANG.some(l=>p.w.has(l)!==mine.has(l)))continue;
    const hit=nm.filter(w=>p.w.has(w)).length/nm.length;
    if(hit<(no?.5:1))continue;
    const off=HARD.filter(w=>p.w.has(w)!==mine.has(w));
    const sh=st.length?st.filter(w=>p.w.has(w)).length/st.length:0;
    if(!no&&sh<.5)continue;
    out.push({p,off,num:!!no,score:hit*2+sh*2-off.length*1.5+Math.min(p.n,10)/20});
  }
  return out.sort((a,b)=>b.score-a.score).slice(0,6);
}
const best=h=>h[0]&&h[0].num&&!h[0].off.length&&h[0].score>=2.4?h[0].p:null;
/* ---- which sales count ---- */
/* The same rules as clean() in the private repository's alerts.py: change both together.
   A sale is [day, price, source, id, title]. PSA's page gives a cert number as the id. */
const isPsa=r=>/^\d{1,10}$/.test(r[3]||''),gradeNo=g=>parseFloat(String(g).match(/[\d.]+/)[0])+(/Pristine/.test(g)?.1:0);
function level(a,least=3,times=3.5,v=r=>r[1]){if(a.length<least)return a;const m=mid(a.map(v));return a.filter(r=>v(r)>=m/times&&v(r)<=m*times)}
function tidy(a,now){const out=[];for(const x of[...a].sort((p,q)=>p[0]-q[0]||p[1]-q[1])){const r=[x[0],+x[1],x[2]||'',String(x[3]||''),x[4]||''];
    if(r[0]>now-366&&!out.some(o=>o[1]===r[1]&&r[0]-o[0]<4&&(!o[3]||!r[3]||o[3]===r[3]||o[3].length!==r[3].length)))out.push(r)}
  for(const p of out.filter(isPsa)){const t=out.filter(r=>r[3]&&!isPsa(r)&&Math.abs(r[0]-p[0])<2&&Math.abs(r[1]-p[1])<=.06*p[1]).sort((a,b)=>Math.abs(a[1]-p[1])-Math.abs(b[1]-p[1]))[0];if(t)out.splice(out.indexOf(t),1)}
  return out}
function clean(c){const now=Math.floor(Date.now()/864e5),m=c.match&&(byKey.get(c.match)||c.last),w=byCard.get(c.id),no=new Set(c.not||[]),keep=new Set(c.keep||[]),left=[];
  let good=tidy([...(w?w.h:[]),...(m&&m.h&&(!w||m.n>w.n)?m.h.map(h=>[h[0],h[1],h[2]||m.s]):[]),...(c.sales||[])],now);
  const drop=(bad,why,sure)=>{bad=bad.filter(r=>sure||!keep.has(r[3]));left.push(...bad.map(r=>({r,why})));good=good.filter(r=>!bad.includes(r))};
  drop(good.filter(r=>r[3]&&no.has(r[3])),'You marked it',1);
  const psa=good.filter(isPsa),named=good.filter(r=>!isPsa(r)&&r[4]),raw=c.grader==='Raw';
  if(/errata/i.test(c.variety||'')){if(named.length>=3)drop(psa,'PSA mixes two versions')}
  else if(c.grader==='PSA'&&psa.length>=5){const a=psa[psa.length-5][0],b=psa[psa.length-1][0];drop(good.filter(r=>r[2]==='eBay'&&!isPsa(r)&&r[0]>a+1&&r[0]<b-1),"Not on PSA's list")}
  const fine=raw?level(good,4,5):level(good);drop(good.filter(r=>!fine.includes(r)&&!isPsa(r)),'Price far from the others');
  if(!raw&&+c.grade&&good.length<3){const mine=+c.grade+(c.pristine?.1:0),N=nearby(c),up=N.filter(o=>gradeNo(o.g)>mine).map(o=>o.all),down=N.filter(o=>gradeNo(o.g)<mine).map(o=>o.all);
    drop(good.filter(r=>!isPsa(r)&&(up.length&&r[1]>2.5*Math.max(...up)||down.length&&r[1]<Math.min(...down)/4)),'Price does not fit the nearby grades')}
  return{good,left}}
/* Two clusters of prices usually mean that two versions are mixed. */
function split(a){const v=a.map(r=>r[1]).sort((x,y)=>x-y);let at=0,big=2.2;for(let i=2;i<v.length-1;i++)if(v[i]/v[i-1]>=big){big=v[i]/v[i-1];at=i}return at?[mid(v.slice(0,at)),mid(v.slice(at))]:null}
function worth(c){
  if(c.manual!=null)return{v:c.manual,why:'Your own value'};
  const h=clean(c).good,n=h.length,was=c.match&&!byKey.get(c.match)&&c.last;if(!n)return was&&was.v?{v:was.v,why:(was.n===1?'1 sale':was.n+' sales')+', last '+was.d,p:was}:null;
  return{v:Math.min(mid(h.map(r=>r[1])),mid(h.slice(-5).map(r=>r[1]))),why:(n===1?'1 sale':n+' sales')+(h.every(isPsa)?' from PSA':'')+', last '+new Date(h[n-1][0]*864e5).toISOString().slice(0,10),p:{h,n,s:'eBay'}};
}
/* Cards that came from the eBay shop count as listed until you say otherwise. */
const onEbay=c=>!c.sold&&(c.listed??/^ebay-\d+$/.test(c.id||''));
const link=c=>!onEbay(c)?'':c.url||(/^ebay-\d+$/.test(c.id||'')?'https://www.ebay.com/itm/'+c.id.slice(5):'');
const certUrl=c=>!c.cert?'':c.grader==='PSA'?'https://www.psacard.com/cert/'+c.cert:c.grader==='CGC'?'https://www.cgccards.com/certlookup/'+c.cert+'/':c.grader==='BGS'?'https://www.beckett.com/grading/card-lookup?item_type=BGS&item_id='+c.cert:'';
const SAFE=/^https:\/\/www\.(ebay|psacard|cgccards|beckett)\.com\//;
/* Ready-made searches the owner can open: sold items on eBay, and the card on PriceCharting. */
function searches(c,g){if(!c.name||/ cert \d+$/.test(c.name))return[];const no=String(c.number||'').split('/')[0],raw=c.grader==='Raw',who=g||(raw?'':c.grader+' '+(c.grade==='Authentic'?'Authentic':(c.pristine?'Pristine ':'')+c.grade)),ja=c.lang&&!['English','Other'].includes(c.lang)?c.lang:'';
  const words=[c.name.replace(/[^\p{L}\p{N}.' -]/gu,' '),no,ja,who].filter(Boolean).join(' ').replace(/\s+/g,' ').trim(),set=String(c.set||'').replace(/^Pokemon /,'').split(' ').slice(0,3).join(' ');
  return[['eBay sold listings','https://www.ebay.com/sch/i.html?_nkw='+encodeURIComponent(words)+'&LH_Sold=1&LH_Complete=1&_sop=13'],['PriceCharting','https://www.pricecharting.com/search-products?type=prices&q='+encodeURIComponent([c.name,set,no].filter(Boolean).join(' '))]]}
/* The eBay listing if there is one, otherwise the grader's page for the cert. */
function jump(c){const e=link(c),u=e||certUrl(c);if(!SAFE.test(u))return null;const a=el('a',e?'View eBay listing':'View cert at '+c.grader,'jump');a.href=u;a.target='_blank';a.rel='noopener';a.setAttribute('aria-label',a.textContent+' for '+c.name);return a}
const nice=t=>t.replace(/\b[a-z]/g,m=>m.toUpperCase()).replace(/\b(Gx|Ex|Vmax|Vstar|Svp|Sr|Lr|Sv\d*)\b/g,m=>m.toUpperCase());

/* ---- nearby grades and CGC population: shown for comparison, never used as the value ---- */
/* Middle of the 5 latest sales, so an old spike does not hide where prices are now. */
const recent=a=>mid([...a].sort((x,y)=>x.d-y.d).slice(-5).map(p=>p.v));
const nearOf=c=>{const no=new Set(c.not||[]),by=new Map();for(const r of(extra.get(c.id)||{}).near||c.near||[])if(!(r[4]&&no.has(r[4])))by.set(r[3],[...(by.get(r[3])||[]),r]);return[...by.values()].flatMap(a=>level(a))};
const nearby=c=>{const m=new Map();for(const[d,v,,g]of nearOf(c)){const o=m.get(g)||{g,p:[],d:0};o.p.push([d,v]);o.d=Math.max(o.d,d);m.set(g,o)}const n=o=>parseFloat(o.g.split(' ')[1])+(/Pristine/.test(o.g)?.1:0);return[...m.values()].map(o=>({...o,v:recent(o.p.map(([d,v])=>({d,v}))),all:o.p.map(x=>x[1]).sort((x,y)=>x-y)[(o.p.length-1)>>1],n:o.p.length})).sort((a,b)=>n(a)-n(b)||a.g.localeCompare(b.g))};
const nearPts=(c,g)=>(nearOf(c)).filter(h=>!g||h[3]===g).map(h=>({d:h[0],v:h[1],s:h[2],g:h[3],id:h[4],t:h[5]})).sort((a,b)=>a.d-b.d);
/* The trend: sales are grouped into equal stretches of time, and the line joins each
   group's middle price, so one odd sale does not bend it. */
function trend(P,from,to,parts=12){const w=(to-from)/parts,m=new Map();for(const p of P){const k=Math.min(parts-1,Math.max(0,Math.floor((p.d-from)/w)));if(!m.has(k))m.set(k,[]);m.get(k).push(p)}
  return[...m.values()].map(a=>({d:a.reduce((n,p)=>n+p.d,0)/a.length,v:mid(a.map(p=>p.v))})).sort((a,b)=>a.d-b.d)}
/* A smooth line that never overshoots the points it joins. */
function curve(p){const n=p.length;if(n<2)return'';const s=[],t=[];for(let i=0;i<n-1;i++)s.push((p[i+1].y-p[i].y)/((p[i+1].x-p[i].x)||1));
  for(let i=0;i<n;i++)t.push(i===0?s[0]:i===n-1?s[n-2]:s[i-1]*s[i]<=0?0:2*s[i-1]*s[i]/(s[i-1]+s[i]));
  let d='M'+p[0].x.toFixed(1)+' '+p[0].y.toFixed(1);for(let i=0;i<n-1;i++){const w=(p[i+1].x-p[i].x)/3;d+='C'+[p[i].x+w,p[i].y+t[i]*w,p[i+1].x-w,p[i+1].y-t[i+1]*w,p[i+1].x,p[i+1].y].map(v=>v.toFixed(1)).join(' ')}return d}
/* How prices moved: the middle of the newest 5 sales against the 5 oldest. */
const moved=P=>P.length<6?null:recent(P)/mid(P.slice(0,Math.min(5,P.length-5)).map(p=>p.v))-1;
const move=t=>t==null?'':Math.abs(t)<.05?'steady':(t>0?'\u25b2 up ':'\u25bc down ')+Math.abs(t*100).toFixed(0)+'%';
const NS='http://www.w3.org/2000/svg',draws=s=>(n,o,tx)=>{const e=document.createElementNS(NS,n);for(const k in o)e.setAttribute(k,o[k]);if(tx!=null)e.textContent=tx;s.append(e);return e};
/* A small chart of one other grade over the past year: just the trend, ending at today's price. */
function tile(c,o){const b=el('button',null,'gt'),P=nearPts(c,o.g),now=Math.floor(Date.now()/864e5),s=document.createElementNS(NS,'svg'),add=draws(s),T=P.length>3?trend(P,now-366,now,9):P,V=T.map(p=>p.v),hi=Math.max(...V),lo=Math.min(...V),X=d=>4+126*Math.max(0,1-(now-d)/366),Y=v=>hi>lo?36-28*(v-lo)/(hi-lo):22,q=T.map(p=>({x:X(p.d),y:Y(p.v)}));
  s.setAttribute('viewBox','0 0 134 42');s.setAttribute('aria-hidden','true');
  if(P.length>3&&q.length>1){const d=curve(q);add('path',{d:d+'L'+q[q.length-1].x+' 42L'+q[0].x+' 42Z',fill:'var(--c1)',opacity:.14});add('path',{d,fill:'none',stroke:'var(--c1)','stroke-width':2.5,'stroke-linecap':'round'});add('circle',{cx:q[q.length-1].x,cy:q[q.length-1].y,r:4,fill:'var(--c1)'})}
  else{add('line',{x1:0,x2:134,y1:41,y2:41,stroke:'var(--line)'});for(const p of q)add('circle',{cx:p.x,cy:p.y,r:4,fill:'var(--c1)'})}
  const t=move(moved(P));b.append(o.g,el('b',usd(o.v)),el('span',[o.n===1?'1 sale':o.n+' sales',t].filter(Boolean).join(', ')),s);b.setAttribute('aria-label',o.g+', recently '+usd(o.v)+', '+(o.n===1?'1 sale':o.n+' sales')+(t?', '+t.slice(t[0]>'z'?2:0)+' over the year':'')+'. Open chart');b.onclick=()=>chart(c,o.g);return b}
const gradeName=c=>c.grade==='10'?(c.pristine?'Pristine 10':'Gem Mint 10'):c.grade==='9.5'?'Mint+ 9.5':c.grade;
const span=a=>{const x=Math.min(...a),y=Math.max(...a);return x===y?x.toLocaleString():x.toLocaleString()+' to '+y.toLocaleString()};
function pop(c){const p=(extra.get(c.id)||{}).pop;if(!p)return null;
  const all=span(p.v.map(v=>v.t)),many=p.v.length>1;let line;
  if(c.grader==='CGC'){const g=gradeName(c),at=v=>c.grade==='Authentic'?v.a:(v.by.find(b=>b[0]===g)||[0,0])[1],num=b=>parseFloat(b.replace(/^\D+/,''))+({'Pristine 10':.1,'Perfect 10':.2}[b]||0),hi=v=>v.by.reduce((n,b)=>n+(num(b[0])>num(g)?b[1]:0),0);
    line='CGC pop: '+span(p.v.map(at))+' at '+(c.grade==='Authentic'?'Authentic':g)+(c.grade==='Authentic'?'':', '+span(p.v.map(hi))+' higher')+', '+all+' graded'}
  else line='CGC pop: '+all+' graded, '+span(p.v.map(v=>v.by.reduce((n,b)=>n+(/10$/.test(b[0])?b[1]:0),0)))+(' at 10');
  return{line:line+(p.sure?'':many?' (more than one version fits)':' (likely match)'),p}}

const cpLine=c=>c.grader+' pop: '+c.cp.at.toLocaleString()+' at '+gradeName(c)+', '+c.cp.hi.toLocaleString()+' higher, '+c.cp.t.toLocaleString()+' graded';
const psaLine=c=>'PSA pop: '+c.psa.at.toLocaleString()+' at '+c.grade+', '+c.psa.hi.toLocaleString()+' higher';

/* ---- help with an eBay listing ---- */
/* Graders leave the game out of many set names, and buyers search for it. */
function game(c){const no=String(c.number||'').toUpperCase(),t=flat([c.set,c.name,c.variety].join(' ')),y=+c.year;
  for(const[r,g]of[[/harry ?potter/,'Harry Potter'],[/one ?piece/,'One Piece'],[/gundam/,'Gundam'],[/fusion ?world/,'Dragon Ball Fusion World'],[/dragon ?ball/,'Dragon Ball'],[/lorcana/,'Disney Lorcana'],[/riftbound/,'Riftbound'],[/union ?arena/,'Union Arena'],[/palworld/,'Palworld'],[/pokemon/,'Pokemon'],[/panini|topps|donruss|bowman/,'']])if(r.test(t))return g;
  if(/^(FB|FS|FP|SB)\d*-\d/.test(no))return'Dragon Ball Fusion World';if(/^(GD\d|EXBP)/.test(no))return'Gundam';if(/^(OP|EB|PRB)\d+-\d/.test(no)||/luffy|nami|zoro/.test(t))return'One Piece';
  if(y>=2001&&y<=2003&&/\/(116|80|140)$/.test(no))return'Harry Potter';return /\/(102|64|62|82|132|130|105|111|75|165)$/.test(no)||y&&y<2004?'Pokemon':''}
/* eBay allows 80 characters. What buyers search for goes in first, the set name only if it fits. */
function title(c){const g=game(c),has=(a,b)=>tok(b).every(t=>tok(a).includes(t)),grade=c.grader==='Raw'?'':c.grader+' '+(c.grade==='Authentic'?'Authentic':(c.pristine?'Pristine ':'')+c.grade),lang=c.lang&&c.lang!=='Other'&&c.lang!=='English'?c.lang:'';
  const part={year:c.year,game:g&&has(c.name+' '+(c.variety||''),g)?'':g,name:c.name,no:c.number?'#'+String(c.number).replace(/^#/,''):'',variety:String(c.variety||'').replace(/,/g,''),lang,set:'',grade},order=['year','game','set','name','no','variety','lang','grade'],text=()=>order.map(k=>part[k]).filter(Boolean).join(' ').replace(/\s+/g,' ').trim();
  const set=String(c.set||'').replace(new RegExp('^'+(g||'\\0')+'\\s*','i'),'');if(set&&!has(text(),set)){part.set=set;if(text().length>80)part.set=''}
  /* The version is what buyers pay for, so it goes last of all. */
  if(text().length>80&&/^Dragon Ball F/.test(part.game))part.game='DBS Fusion World';for(const k of['year','game'])if(text().length>80)part[k]='';return text()}
let selling=null;
const count=()=>{const n=$('st').value.length;$('sn').textContent=n+' of 80 characters';$('sn').className=n>80?'down':''};
function sell(c){selling=c.id;$('sh').textContent='List '+c.name;$('st').value=title(c);count();$('sc').textContent='Copy title';$('sa').value=c.ask??'';$('se').textContent='';
  const h=clean(c).good.slice(-5),v=h.map(r=>r[1]),near=nearby(c),say1=a=>a.length===1?usd(a[0]):usd(Math.min(...a))+' to '+usd(Math.max(...a));
  $('sp').replaceChildren(...(v.length?[el('b',v.length===1?'Last sold for '+usd(v[0]):'Last '+v.length+' sold for '+say1(v)),el('span',(v.length>1?'Middle price '+usd(mid(v))+'. ':'')+'Newest: '+iso(h[h.length-1][0])+(v.length<3?'. Few sales, so treat this as a rough guide.':'.'))]:[el('b','No sales found in this grade')]),...(near.length&&v.length<3?[el('span','Other grades: '+near.slice(0,4).map(o=>o.g+' '+usd(o.v)).join(', '))]:[]));
  $('sl').showModal()}
$('st').oninput=count;
$('sc').onclick=async()=>{try{await navigator.clipboard.writeText($('st').value);$('sc').textContent='Copied'}catch{$('st').select();$('sc').textContent='Press and hold to copy'}};
$('sq').onclick=()=>$('sl').close();
$('sf').onsubmit=async e=>{e.preventDefault();const t=$('sa').value.replace(/[$,\s]/g,''),n=parseFloat(t);if(t&&!(n>=0)){$('se').textContent='Enter the price as a number, such as 45.';return}
  $('sm2').disabled=true;try{await db.doc('cards/'+selling).update({listed:true,...(t?{ask:n}:{})});$('sl').close();say('Marked as listed.')}catch{$('se').textContent='That was not saved. Try again.'}$('sm2').disabled=false};

/* ---- sold cards and taxes ---- */
const today=()=>new Date(Date.now()-new Date().getTimezoneOffset()*6e4).toISOString().slice(0,10),money=i=>{const t=$(i).value.replace(/[$,\s]/g,'');return t===''?null:/^\d*\.?\d+$|^\d+\.$/.test(t)?+t:NaN};
let ledger=null,selt=null,feeSet=false,year=+today().slice(0,4),actual=null;
const SF=['oprice','oship','ofee','oad','olabel','opaid','oextra'];
/* line is a row of the tax report, for a sale that is only in eBay's report. */
function sold(c,line){selt=c||line;actual=line&&line.from==='eBay report'?line:c&&c.sold&&ledger?Tax.report(cards,ledger,c.sold.date.slice(0,4)).rows.find(q=>q.card&&q.card.id===c.id&&q.from==='eBay report')||null:null;
  const s=c&&c.sold||{},put=(i,v)=>$(i).value=v==null?'':v;$('oh').textContent=(c&&!c.sold?'Sold ':'Sale of ')+(c?c.name:line.n);$('oerr').textContent='';$('ofs').hidden=!!actual;$('ofs').disabled=!!actual;
  $('oact').textContent=actual?'eBay report: sold for '+usd(actual.sale)+(actual.ship?' plus '+usd(actual.ship)+' shipping':'')+(actual.refund?', refunded '+usd(actual.refund):'')+', fees and costs '+usd(Tax.sum(Object.values(actual.f)))+'.':c&&s.est?'The price is from your listing and the fee is an estimate. If you took an offer, correct the price.':'';
  put('odate',s.date||today());put('oprice',s.price??(c&&c.ask));put('oship',s.ship);put('ofee',s.fee);put('oad',s.ad);put('olabel',s.label);const e=c||ledger[line.key]||{};put('opaid',e.paid);put('oextra',e.extra);
  feeSet=!!(c&&c.sold&&!s.est);if(!feeSet)guess();$('oun').hidden=!(c&&c.sold);$('so').showModal()}
function guess(){if(feeSet)return;const p=money('oprice'),h=money('oship')||0;$('ofee').value=p?Tax.estimate(p,h).toFixed(2):''}
$('oprice').oninput=$('oship').oninput=guess;$('ofee').oninput=()=>{feeSet=true};$('ox').onclick=()=>$('so').close();
$('of').onsubmit=async e=>{e.preventDefault();const v=Object.fromEntries(SF.map(i=>[i.slice(1),money(i)]));if(Object.values(v).some(Number.isNaN))return void($('oerr').textContent='Enter amounts as numbers, such as 45 or 4.50.');
  const c=selt&&selt.id?cards.find(x=>x.id===selt.id):null;if(!actual&&(v.price==null||!$('odate').value))return void($('oerr').textContent='Enter the sale price and date.');$('osave').disabled=true;
  try{if(c)await db.doc('cards/'+c.id).update({paid:v.paid,extra:v.extra,...(actual?{}:{listed:false,sold:{...(c.sold||{}),item:Tax.itemOf(c),date:$('odate').value,price:v.price,ship:v.ship||0,fee:v.fee||0,ad:v.ad||0,label:v.label||0,est:false}})});
    else{const k=selt.key;ledger=await db.book('Save what a card cost',m=>{if(m[k])Object.assign(m[k],{paid:v.paid,extra:v.extra})})}
    $('so').close();say('Sale saved.');if($('tx').open)taxes()}catch{$('oerr').textContent='That was not saved. Try again.'}$('osave').disabled=false};
$('oun').onclick=async()=>{const c=cards.find(x=>x.id===selt.id),i=Tax.itemOf(c);try{await db.doc('cards/'+c.id).update({sold:null,listed:false,...(i?{unsold:[...(c.unsold||[]),i],skip:i}:{})});$('so').close();say(c.name+' is back in your inventory.')}catch{$('oerr').textContent='That was not saved. Try again.'}};
function taxes(){const all=[...cards.filter(c=>c.sold).map(c=>c.sold.date),...Object.values(ledger||{}).map(e=>e.d)].map(d=>+String(d).slice(0,4)).filter(Boolean),ys=[...new Set([+today().slice(0,4),year,...all])].sort((a,b)=>b-a);
  $('ty').replaceChildren(...ys.map(y=>{const o=el('option',y);o.value=y;o.selected=y===year;return o}));
  const R=Tax.report(cards,ledger||{},year),t=R.t,line=(a,b,c)=>{const d=el('div',null,c||'');d.append(el('span',a),el('b',usd(b)));return d},neg=n=>n?-n:0;
  $('tp').textContent=usd(t.profit);$('tpl').textContent='Profit in '+year+' from '+(R.sales===1?'1 sale':R.sales+' sales');
  $('ts').replaceChildren(line('Card sales',t.sale),...(t.ship?[line('Shipping buyers paid',t.ship)]:[]),...(t.refund?[line('Refunds',neg(t.refund))]:[]),...R.names.map(n=>line(n,neg(t.f[n]))),line('What the cards cost you',neg(t.paid)),...(t.extra?[line('Grading and other card costs',neg(t.extra))]:[]));
  const warn=[R.unknown?(R.unknown===1?'1 sale is':R.unknown+' sales are')+' missing what you paid, so the profit shown is too high.':'',R.guess?(R.guess===1?'1 sale uses':R.guess+' sales use')+' an estimated price and fee. Load your eBay report to replace '+(R.guess===1?'it.':'them.'):''].filter(Boolean);
  $('tw').replaceChildren(...warn.map(x=>el('p',x)));$('tw').hidden=!warn.length;$('tcsv').disabled=!R.rows.length;
  $('tl').replaceChildren(...[...R.rows].reverse().map(q=>{const li=el('li',null,'pick'),b=el('button',null,'trow'),x=el('span');x.append(el('span',q.n,'nm'),el('small',iso(Date.parse(q.d)/864e5)+', '+(q.cost?'cost':q.from==='Estimate'?'estimate':q.from==='You'?'entered by you':'from eBay')+(q.known?'':', add what you paid')));b.append(x,el('b',usd(q.profit)));
    if(!q.cost)b.onclick=()=>sold(q.card&&cards.find(c=>c.id===q.card.id),q);else if(q.from==='You'){b.setAttribute('aria-label','Remove cost: '+q.n);b.onclick=()=>{$('tmsg').replaceChildren('Remove '+q.n+'? ');const y=el('button','Remove');y.type='button';y.onclick=async()=>{try{ledger=await db.book('Remove a cost',m=>{delete m[q.key]});$('tmsg').textContent='Removed.';taxes()}catch{$('tmsg').textContent='That was not removed. Try again.'}};$('tmsg').append(y);$('tmsg').scrollIntoView({block:'center'})}}else b.disabled=true;li.append(b);return li}));return R}
$('taxBtn').onclick=async()=>{if(!db)return;$('tmsg').textContent=ledger?'':'Loading your eBay records';taxes();$('tx').showModal();try{ledger=await db.ledger();$('tmsg').textContent='';taxes()}catch(e){$('tmsg').textContent='Your eBay records could not be loaded. '+(e.say||'Close this and try again.')}};
$('tq').onclick=()=>$('tx').close();$('ty').onchange=()=>{year=+$('ty').value;taxes()};
$('trep').onchange=async e=>{const files=[...e.target.files];e.target.value='';if(!files.length)return;if(!ledger)return void($('tmsg').textContent='Your records are still loading. Try again in a moment.');$('tmsg').textContent='Reading the report';
  try{const rows={},skip={};for(const f of files){const p=Tax.parse(await f.text());Object.assign(rows,p.rows);for(const[k,n]of Object.entries(p.skipped))skip[k]=(skip[k]||0)+n}
    const n=Object.keys(rows).length;if(!n)throw Object.assign(new Error(),{message:'There are no sales or fees in that report.'});const before=new Set(Object.keys(ledger));
    ledger=await db.book('Load an eBay report',m=>{for(const[k,v]of Object.entries(rows))m[k]={...v,...(m[k]&&m[k].paid!=null?{paid:m[k].paid}:{}),...(m[k]&&m[k].extra!=null?{extra:m[k].extra}:{})}});
    const ch=[];for(const v of Object.values(rows))if(v.t==='Order'&&v.i){const c=cards.find(c=>!c.sold&&Tax.itemOf(c)===v.i&&!(c.unsold||[]).includes(v.i));if(c)ch.push([c.id,{listed:false,sold:{item:v.i,date:v.d,price:v.s||0,ship:v.h||0,fee:Tax.sum(Object.values(v.f)),ad:0,label:0,est:false}}])}
    if(ch.length)await db.patch('Mark cards sold on eBay',ch);year=Math.max(...Object.values(rows).map(v=>+v.d.slice(0,4)));taxes();
    const fresh=Object.keys(rows).filter(k=>!before.has(k)).length,odd=Object.entries(skip).map(([k,n])=>n+' "'+k+'"').join(', ');$('tmsg').textContent=(fresh?fresh+' new lines added.':'Nothing new, that report was already loaded.')+(ch.length?' '+ch.length+(ch.length===1?' card':' cards')+' marked as sold.':'')+(odd?' Not counted, please check these yourself: '+odd+'.':'')}
  catch(x){$('tmsg').textContent=x.say||x.message||'That file could not be read.'}};
$('tcf').onsubmit=async e=>{e.preventDefault();const a=money('tca');if(!(a>0)||!$('tcd').value)return void($('tmsg').textContent='Enter the cost as a number, and a date.');if(!ledger)return void($('tmsg').textContent='Your records are still loading. Try again in a moment.');
  try{const k='cost-'+Date.now(),r={t:'Cost',d:$('tcd').value,kind:$('tck').value,a:Tax.r2(a),n:$('tcn').value.trim()||$('tck').value};ledger=await db.book('Add a cost',m=>{m[k]=r});year=+r.d.slice(0,4);$('tca').value=$('tcn').value='';taxes();$('tmsg').textContent='Cost added.'}catch{$('tmsg').textContent='That was not saved. Try again.'}};
$('tcsv').onclick=()=>downloads.save({filename:'card-sales-'+year+'.csv',data:'\ufeff'+Tax.sheet(Tax.report(cards,ledger||{},year))});

/* ---- list ---- */
let show='';
function draw(){
  const mine=cards.filter(c=>!c.sold),gone=cards.length-mine.length,w=mine.map(c=>[c,worth(c)]),tot=w.reduce((a,[,x])=>a+(x?x.v:0),0),paid=w.filter(([c,x])=>c.paid!=null&&x),cost=paid.reduce((a,[c])=>a+c.paid,0),gain=paid.reduce((a,[c,x])=>a+x.v-c.paid,0),no=w.filter(x=>!x[1]).length,asks=cards.reduce((a,c)=>a+(onEbay(c)&&c.ask||0),0);
  $('total').textContent='$'+Math.round(tot).toLocaleString('en-US');
  if(!loaded)return;
  $('sum').textContent=cards.length?[mine.length+(mine.length===1?' card':' cards'),paid.length?usd(gain,true)+' on '+usd(cost)+' paid':'',no?no+' without a recorded sale price':'',asks?'listed for $'+Math.round(asks).toLocaleString('en-US'):''].filter(Boolean).join(', '):'Your collection, valued from real sales';
  const n=cards.filter(onEbay).length;$('flt').hidden=!cards.length;$('flt').replaceChildren(...[['','All '+mine.length],['on','On eBay '+n],['off','Not on eBay '+(mine.length-n)],...(gone?[['sold','Sold '+gone]]:[])].map(([k,t])=>{const b=el('button',t);b.setAttribute('aria-pressed',show===k);b.onclick=()=>{show=k;draw()};return b}));
  $('empty').hidden=!!cards.length;$('tools').hidden=!cards.length;$('csv').hidden=!cards.length||!downloads;
  const q=tok($('q').value),by=$('sort').value,val=x=>x[1]?x[1].v:-1,gn=x=>x[1]&&x[0].paid!=null?x[1].v-x[0].paid:-1e9;
  if(show==='sold'&&!gone)show='';const rows=(show==='sold'?cards.filter(c=>c.sold).map(c=>[c,{v:+c.sold.price||0,why:(c.sold.est?'Estimated sale, ':'Sold ')+c.sold.date}]):w).filter(([c])=>(!show||show==='sold'||onEbay(c)===(show==='on'))&&q.every(t=>flat([c.name,c.set,c.number,c.year,c.grader,c.grade,c.variety,c.cert].join(' ')).includes(t)));
  rows.sort({new:(a,b)=>(b[0].added||'').localeCompare(a[0].added||''),val:(a,b)=>val(b)-val(a),gain:(a,b)=>gn(b)-gn(a),ask:(a,b)=>(b[0].ask??-1)-(a[0].ask??-1),name:(a,b)=>a[0].name.localeCompare(b[0].name),none:(a,b)=>(a[1]?1:0)-(b[1]?1:0)}[by]);
  $('list').replaceChildren(...rows.map(([c,x])=>{
    const li=el('li'),b=el('button',null,'card'),s=el('div',null,'slab '+c.grader+(c.pristine&&c.grader==='CGC'&&c.grade==='10'?' pris':'')),m=el('div'),v=el('div',x?usd(x.v):'No price','val');
    s.append(el('span',c.grader==='Raw'?'Raw':c.grader),el('b',c.grade==='Authentic'?'Auth':c.grade||'\u2013'));
    m.append(el('div',c.name+(c.number?' #'+c.number.replace(/^#/,''):''),'nm'),el('small',[c.year,c.set,c.variety,c.pristine?'Pristine':'',c.lang!=='English'?c.lang:''].filter(Boolean).join(', ')));
    const hint=!x&&!c.pending&&find(c).length;m.append(el('small',c.pending?c.note||'Waiting for card details':x?x.why:hint?'Possible match, tap to check':c.grader==='Raw'?'Not graded':clean(c).left.length?'Sales found, but they look like other versions':'No recorded sales yet'));const nb=c.sold?[]:nearby(c),pp=c.sold?null:pop(c);if(c.sold){m.append(el('span',c.paid==null?'Add what you paid':'Profit in Sold and taxes','tag'))}if(c.psa)m.append(el('small',psaLine(c)));if(c.cp&&!pp)m.append(el('small',cpLine(c)));if(pp)m.append(el('small',pp.line));if(onEbay(c))m.append(el('span','On eBay'+(c.ask!=null?', '+usd(c.ask):''),'tag'));else if(c.ask!=null&&!c.sold)m.append(el('small','Asking '+usd(c.ask)));
    if(x&&c.paid!=null){const d=x.v-c.paid;v.append(el('small',usd(d,true),d>=0?'up':'down'))}
    b.append(s,m,v);b.onclick=()=>open(c);const k=el('button',null,'chart');k.setAttribute('aria-label','Price chart for '+c.name);k.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4v16h16M8 15l4-5 3 3 5-7"/></svg>';k.onclick=()=>chart(c);li.className='item'+(onEbay(c)?' gold':'');li.append(b,k);const go=jump(c),acts=el('div',null,'acts2');if(go)acts.append(go);li.append(acts);if(!c.pending){const b=el('button',c.sold?'Edit sale':'Mark as sold','jump sell2');b.setAttribute('aria-label',(c.sold?'Edit sale of ':'Mark as sold: ')+c.name);b.onclick=()=>sold(c);acts.append(b)}if(!c.sold&&!onEbay(c)&&!c.pending&&!/ cert \d+$/.test(c.name)){const b=el('button','List this card','jump sell');b.setAttribute('aria-label','List '+c.name+' on eBay');b.onclick=()=>sell(c);acts.append(b)}if(nb.length){const t=el('div',null,'gs');t.setAttribute('role','group');t.setAttribute('aria-label','Other grades of '+c.name);t.append(...nb.map(o=>tile(c,o)));li.append(t)}return li}));
  if(cards.length&&!rows.length)$('list').append(el('li','No cards to show here.'));
}

/* ---- check and save ---- */
const read=()=>{const c={};F.forEach(k=>c[k]=$(k).value.trim());c.pristine=$('pristine').checked&&+c.grade===10&&c.grader!=='PSA';for(const k of['paid','manual','ask']){const n=parseFloat(c[k].replace(/[$,]/g,''));c[k]=c[k]&&n>=0?n:null}c.listed=$('listed').checked;const it=(c.listed&&$('url').value.match(/^\s*(?:https?:\/\/)?(?:www\.|m\.)?ebay\.com\/itm\/(?:[^\s\/?]+\/)?(\d{9,15})/i)||[])[1];c.url=it?'https://www.ebay.com/itm/'+it:'';c.grade=c.grader==='Raw'?'':/^auth/i.test(c.grade)?'Authentic':String(+c.grade||'');return c};
let chosen=null,touched=false;
function hits(){
  const raw=$('grader').value==='Raw';$('grade').required=!raw;$('grade').disabled=raw;
  const c=read(),h=find(c),b=best(h);
  $('prw').hidden=!(+c.grade===10&&c.grader!=='PSA');
  if(!touched)chosen=b?key(b):null;
  if(chosen&&!h.some(x=>key(x.p)===chosen)&&touched)chosen=null;
  const mk=(k,node)=>{const l=el('label',null,'pick'),i=el('input');i.type='radio';i.name='hit';i.checked=chosen===k;i.onchange=()=>{chosen=k;touched=true};l.append(i,node);return l};
  $('hits').replaceChildren(...h.map(x=>{const s=el('span',nice(x.p.t));s.append(el('small',usd(x.p.v)+' typical, '+(x.p.n===1?'1 sale':x.p.n+' sales from '+usd(x.p.lo)+' to '+usd(x.p.hi))+', last '+x.p.d+', '+x.p.s));if(x.p.n>1&&x.p.hi>x.p.lo*2)s.append(el('small','Prices vary a lot, so check the version','warn'));if(x.off.length)s.append(el('small','Version may differ: '+x.off.join(', '),'warn'));return mk(key(x.p),s)}),mk(null,el('span',h.length?'None of these':c.grader==='Raw'?'Recorded sales cover graded cards only':'No recorded sales for this card and grade yet')));
}
function open(c,note){
  cur=c;touched=!!(c&&c.id);chosen=c&&c.match||null;
  F.forEach(k=>$(k).value=c&&c[k]!=null?c[k]:k==='grader'?'PSA':k==='lang'?'English':'');
  $('pristine').checked=!!(c&&c.pristine);$('listed').checked=!!(c&&onEbay(c));$('urlw').hidden=!$('listed').checked;$('url').value=c?link(c):'';if(c&&c.pending&&/ cert \d+$/.test(c.name))$('name').value='';$('dt').textContent=c&&c.id?'Edit card':'Check this card';$('del').hidden=!(c&&c.id);
  $('dn').replaceChildren(...(note?[el('p',note,'warn')]:[]));for(const[u,x]of c?[[link(c),'Open the eBay listing'],[certUrl(c),'Look up this cert at '+c.grader]]:[])if(SAFE.test(u)){const a=el('a',x);a.href=u;a.target='_blank';a.rel='noopener';a.style.cssText='color:inherit;display:block;padding:8px 0';$('dn').append(a)}hits();
  if(!$('dlg').open)$('dlg').showModal();
}
const next=()=>{$('dlg').close();cur=null;if(queue.length)open(queue.shift(),'')};
$('listed').onchange=()=>{$('urlw').hidden=!$('listed').checked};
$('f').addEventListener('input',e=>{if(e.target.name!=='hit'){if(!['paid','manual','ask','cert','listed','url'].includes(e.target.id)){touched=false;hits()}}});
$('f').onsubmit=async e=>{e.preventDefault();
  if(!db)return say('Saving is not available here. Unlock the page first.');
  const c=read(),p=chosen&&byKey.get(chosen);
  if(c.listed&&$('url').value.trim()&&!c.url){$('dn').replaceChildren(el('p','That is not an eBay listing link. It should look like ebay.com/itm/ and a number. You can leave it blank.','warn'));$('dlg').scrollTop=0;return}
  if(!c.url)delete c.url;
  if(!c.listed){const m=listing(c.cert,c.grader),was=cur&&(link(cur).match(/\d+$/)||[])[0]||cur&&cur.skip||m&&m.sure&&m.x.id;if(was)c.skip=was}
  const dup=c.cert&&cards.find(x=>!x.pending&&x.cert===c.cert&&x.grader===c.grader&&x.id!==(cur&&cur.id));
  if(dup&&$('save').dataset.ok!==c.cert){$('dn').replaceChildren(el('p','You already saved cert '+c.cert+'. Tap save again to keep both.','warn'));$('save').dataset.ok=c.cert;$('dlg').scrollTop=0;return}
  const wait=!(cur&&cur.id)&&c.cert&&cards.find(x=>x.pending&&x.cert===c.cert&&x.grader===c.grader);if(wait)cur={...wait};
  const id=cur&&cur.id||Date.now().toString(36)+Math.random().toString(36).slice(2,7);
  const same=cur&&cur.cert===c.cert&&cur.grader===c.grader,d={...(same&&cur.psa&&cur.grade===c.grade?{psa:cur.psa}:{}),...(same&&cur.pop?{pop:cur.pop}:{}),...(same&&cur.grade===c.grade&&!!cur.pristine===!!c.pristine?Object.fromEntries(['sales','read','near','looked','cp'].filter(k=>cur[k]!=null).map(k=>[k,cur[k]])):{}),...(cur&&cur.log?{log:cur.log}:{}),...c,match:chosen,last:p?{v:p.v,n:p.n,d:p.d}:chosen&&cur&&cur.last||null,added:cur&&cur.id?cur.added||'':new Date().toISOString()};
  $('save').disabled=true;
  try{await db.doc('cards/'+id).set(d);say('Saved '+c.name+'.');next()}catch(x){$('dn').replaceChildren(el('p','That did not save. Check your connection and try again.','warn'));$('dlg').scrollTop=0}
  $('save').disabled=false;
};
$('cancel').onclick=next;
$('del').onclick=async()=>{const c=cur,{id,...d}=c;try{await db.doc('cards/'+id).delete();next();say('Removed '+c.name+'.',['Undo',()=>db.doc('cards/'+id).set(d).then(()=>say('Restored '+c.name+'.'),()=>say('Could not restore it.'))])}catch(x){say('That card was not removed. Try again.')}};

/* ---- the owner's public eBay shop, with cert numbers read from each listing's photos ---- */
let shop=[],left=[];
const bare=s=>String(s||'').replace(/\D/g,'').replace(/^0+/,'');
/* An exact number is a match. A printed number that is one digit off is only a suggestion. */
function listing(cert,grader){const n=bare(cert);if(n.length<6)return null;
  const same=shop.filter(x=>[...x.sure,...x.read].some(v=>bare(v)===n)),hit=same.find(x=>x.g===grader)||same[0];if(hit)return{x:hit,sure:true};
  const near=v=>{v=bare(v);if(v.length===n.length)return[...v].filter((d,i)=>d!==n[i]).length===1;const[a,b]=v.length<n.length?[v,n]:[n,v];return b.length-a.length===1&&b.includes(a)};
  const m=shop.filter(x=>x.g===grader&&!x.sure.length&&x.read.some(near));return m.length===1?{x:m[0],sure:false}:null}
const owned=x=>cards.find(c=>c.id==='ebay-'+x.id||(c.url||'').endsWith('/itm/'+x.id));
const itm=x=>'https://www.ebay.com/itm/'+x.id;
/* Listings that eBay says sold, or that ended without a sale. */
let swept=false;
function sweep(){if(swept||!loaded||!left.length||!db)return;swept=true;const ch=[];let n=0;
  for(const x of left){const c=cards.find(c=>!c.sold&&onEbay(c)&&Tax.itemOf(c)===x.id&&!(c.unsold||[]).includes(x.id));if(!c)continue;
    if(x.s==='sold'){n++;ch.push([c.id,{listed:false,sold:{item:x.id,date:x.d,price:x.p,ship:0,fee:Tax.estimate(x.p,0),ad:0,label:0,est:true}}])}else ch.push([c.id,{listed:false,skip:x.id,unsold:[...(c.unsold||[]),x.id]}])}
  if(ch.length)db.patch('Update sold and ended listings',ch).then(()=>say(n?(n===1?'1 card sold on eBay.':n+' cards sold on eBay.')+' Check the price and add what you paid.':'A listing that ended was updated.',n?['Show',()=>{show='sold';draw()}]:null),()=>{swept=false})}

/* Cards listed on eBay after they were added get flagged the next time the page opens. */
let synced=false;
function sync(){if(synced||!loaded||!shop.length||!db)return;synced=true;const ch=[],twins=[];
  for(const c of cards){if(!c.cert||c.sold)continue;const m=listing(c.cert,c.grader),e=m&&m.sure&&m.x.g===c.grader&&owned(m.x);
    /* The same slab was scanned before its listing was known: keep one card. */
    if(e&&e.id!==c.id&&c.id.startsWith('cert-')&&(!e.cert||bare(e.cert)===bare(c.cert))){twins.push([c.id,e.id]);continue}
    if(onEbay(c)&&(link(c)||!c.listed))continue;if(m&&m.sure&&m.x.g===c.grader&&m.x.id!==c.skip&&!owned(m.x))ch.push([c.id,{listed:true,url:itm(m.x),...(c.ask==null&&m.x.p?{ask:m.x.p}:{})}])}
  if(twins.length)db.combine(twins).then(()=>say(twins.length===1?'1 scanned card was combined with its eBay listing.':twins.length+' scanned cards were combined with their eBay listings.'),()=>{synced=false});
  if(ch.length)db.patch('Mark cards found on eBay',ch).then(()=>say(ch.length===1?'1 card was found in your eBay shop and marked.':ch.length+' cards were found in your eBay shop and marked.'),()=>{synced=false})}

/* ---- add by cert number: typed in or scanned ---- */
const row=(g,n,on,info)=>{const d=el('div',null,'cr'),s=el('select'),i=el('input'),x=el('button','\u00d7');for(const v of['PSA','CGC','BGS','SGC'])s.append(el('option',v));s.value=g||'PSA';s.setAttribute('aria-label','Graded by');i.value=n||'';i.inputMode='numeric';i.setAttribute('aria-label','Cert number');i.placeholder='Cert number';x.type='button';x.setAttribute('aria-label','Remove this number');x.onclick=()=>{d.remove();if(!$('crs').children.length)$('ce').close()};const l=el('label',null,'check'),k=el('input');k.type='checkbox';k.checked=!!on;l.append(k,'Listed on eBay');const o=el('small');o.className='shopnote';d.info=info;if(info)d.append(el('div',(info.name||'Name not read')+(info.number?' #'+info.number:'')+', '+[info.year,info.set,info.variety,info.grade&&'grade '+info.grade+(info.pristine?' Pristine':'')].filter(Boolean).join(', '),'shopnote'));d.append(s,i,x,l,o);
  const look=()=>{const m=listing(i.value,s.value),e=m&&owned(m.x),done=cards.find(c=>c.grader===s.value&&c.cert&&bare(c.cert)===bare(i.value));d.hit=m&&m.sure?m.x:null;
    if(m&&m.sure){if(m.x.g&&m.x.g!==s.value)s.value=m.x.g;k.checked=true;o.textContent='Found in your eBay shop: '+m.x.t+(m.x.p?', '+usd(m.x.p):'')+'.'+(e?bare(e.cert)===bare(i.value)?' Already in your inventory.':' It is in your inventory, so this adds the cert number to that card.':'')}
    else{if(d.auto)k.checked=!!on;o.textContent=done?done.pending&&info?'This fills in the details that are missing.':'Already in your inventory.':m?'Might be your listing: '+m.x.t+'. Its photo was hard to read, so tick the box if it is the same card.':shop.length&&bare(i.value).length>6?'Not found in your eBay shop.':''}
    d.auto=!!d.hit};i.oninput=look;s.onchange=look;look();return d};
function check(list,note){$('ch').textContent=note||'Type the number printed on the label. CGC and SGC cards fill in within a few minutes, and PSA cards overnight.';$('crs').replaceChildren(...(list.length?list:[{}]).map(c=>row(c.grader,c.cert,false,c.info)));if(!$('ce').open)$('ce').showModal();if(!list.length)$('crs').querySelector('input').focus()}
$('byCert').onclick=()=>check([]);$('cmore').onclick=()=>$('crs').append(row($('crs').lastElementChild?.querySelector('select').value));$('cx').onclick=()=>$('ce').close();
$('cf').onsubmit=async e=>{e.preventDefault();
  const n=[...$('crs').children].map(d=>({grader:d.querySelector('select').value,cert:d.querySelector('input').value.replace(/\D/g,''),listed:d.querySelector('[type=checkbox]').checked,hit:d.hit,info:d.info})).filter(c=>c.cert||c.info);
  if(!n.length||n.some(c=>c.cert.length<6||c.cert.length>14)){$('ch').textContent='Check the number. It should have 6 to 14 digits.';return}
  /* Cards read by Claude arrive with their details, so they need no lookup. */
  const full=n.filter(c=>{if(!c.info||!c.info.name)return false;const e=c.hit&&owned(c.hit);if(e&&!e.pending)return false;const old=cards.find(x=>x.grader===c.grader&&bare(x.cert)===bare(c.cert));if(old&&!old.pending)return false;c.done=true;c.old=old;return true});
  const link2=n.filter(c=>{const e=c.hit&&owned(c.hit);if(!e||bare(e.cert)===bare(c.cert))return false;c.own=e;return true}),have=c=>cards.some(x=>x.grader===c.grader&&bare(x.cert)===bare(c.cert)),seen=new Set(),fresh=n.filter(c=>{const k=c.grader+c.cert;if(c.done||c.own||have(c)||seen.has(k))return false;seen.add(k);return true}),auto=fresh.filter(c=>c.grader!=='BGS'),hand=fresh.filter(c=>!auto.includes(c)),dup=n.length-fresh.length-link2.length-full.length;
  $('cs').disabled=true;
  try{if(full.length)await db.fill(full.map(c=>{const d={...c.info,grader:c.grader,cert:c.cert,pristine:!!c.info.pristine&&c.grader!=='PSA',listed:c.listed,...(c.hit&&c.listed?{url:itm(c.hit)}:c.hit?{skip:c.hit.id}:{}),...(c.hit&&c.listed&&c.hit.p?{ask:c.hit.p}:{}),added:c.old&&c.old.added||new Date().toISOString()},b=best(find(d));if(b){d.match=key(b);d.last={v:b.v,n:b.n,d:b.d}}return[c.old?c.old.id:'cert-'+c.grader.toLowerCase()+'-'+c.cert,d]}));
    if(link2.length)await db.patch('Add cert numbers',link2.map(c=>[c.own.id,{cert:c.cert,listed:c.listed}]));
    if(auto.length)await db.add(auto.map(c=>['cert-'+c.grader.toLowerCase()+'-'+c.cert,{name:c.grader+' cert '+c.cert,set:'',number:'',year:'',grader:c.grader,grade:'',variety:'',lang:'English',cert:c.cert,pristine:false,paid:null,manual:null,ask:c.hit&&c.listed&&c.hit.p||null,match:null,last:null,listed:c.listed,...(c.hit&&c.listed?{url:itm(c.hit)}:c.hit?{skip:c.hit.id}:{}),pending:true,added:new Date().toISOString()}]));
    $('ce').close();say([full.length?(full.length===1?'1 card saved':full.length+' cards saved')+' with details.':'',link2.length?'Matched '+link2.map(c=>c.own.name).join(', ')+' to your eBay listing and added the cert number.':'',auto.length?auto.length+(auto.length===1?' card added. Its details will':' cards added. Their details will')+' appear in a few minutes.':'',dup?dup+' already in your inventory.':''].filter(Boolean).join(' '),['Scan another',()=>{say('');Scan.open(found)}]);
    if(hand.length){queue.push(...hand.map(c=>({name:'',set:'',number:'',year:'',grade:'',variety:'',lang:'English',paid:null,manual:null,ask:c.hit&&c.listed&&c.hit.p||null,...(c.hit&&c.listed?{url:itm(c.hit)}:{}),grader:c.grader,cert:c.cert,listed:c.listed})));open(queue.shift(),'Type in the details for this card. '+hand[0].grader+' has no free lookup.')}
  }catch(x){$('ch').textContent='That did not save. '+(x.say||'Check your connection and try again.')}
  $('cs').disabled=false};
/* Cards sent from the Claude scanner arrive after the # in the address, which never leaves this device.
   They are only text until you check them and tap Add. */
let incoming=null;
function catchCards(){const m=location.hash.match(/^#add=([\w-]{4,60000})$/);if(!m)return;history.replaceState(null,'',location.pathname);
  try{const a=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(m[1].replace(/-/g,'+').replace(/_/g,'/')),c=>c.charCodeAt(0)))),t=(x,k,n=120)=>typeof x[k]==='string'?x[k].slice(0,n).trim():'';
    incoming=(Array.isArray(a)?a:[]).slice(0,40).filter(x=>x&&typeof x==='object').map(x=>({grader:['PSA','CGC','BGS','SGC'].includes(x.grader)?x.grader:'PSA',cert:t(x,'cert').replace(/\D/g,'').slice(0,14),info:{name:t(x,'name'),set:t(x,'set'),number:t(x,'number',40),year:t(x,'year').replace(/\D/g,'').slice(0,4),grade:/^(10|[1-9](\.5)?|Authentic)$/.test(t(x,'grade'))?x.grade:'',pristine:x.pristine===true,variety:t(x,'variety'),lang:['Japanese','Chinese','Korean','Other'].includes(x.lang)?x.lang:'English'}}))}catch{incoming=null}
  if(incoming&&incoming.length){const p=document.getElementById('lmsg');if(p)p.textContent='Unlock to add '+(incoming.length===1?'the card':'the '+incoming.length+' cards')+' you scanned with Claude.';receive()}}
let settled=false;
function receive(){if(!incoming||!incoming.length||!loaded||!settled||$('ce').open)return;const a=incoming;incoming=null;check(a,'Read by Claude. Check each cert number against its label, then add '+(a.length===1?'it.':'them.'))}
const found=(list,note)=>check(list,note||'Check this against the label, then add it.');
$('scanBtn').onclick=()=>Scan.open(found);

/* ---- price chart ---- */
let shown=null,range=366,focus=null;
const DAY=864e5,iso=d=>new Date(d*DAY).toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
const mid=a=>{const s=[...a].sort((x,y)=>x-y),n=s.length;return n%2?s[(n-1)/2]:(s[n/2-1]+s[n/2])/2};
function points(c){const x=worth({...c,manual:null}),p=x&&x.p,own=(c.log||[]).map((l,i)=>({d:l.d,v:l.v,s:'You',i}));
  return[...(p&&p.h||[]).map(h=>({d:h[0],v:h[1],s:h[2]||p.s,id:h[3],t:h[4]})),...own].sort((a,b)=>a.d-b.d)}
function chart(c,g){shown=c.id;focus=g||null;$('ld').value=new Date(Date.now()-new Date().getTimezoneOffset()*6e4).toISOString().slice(0,10);$('lp').value='';const P=g?nearPts(c,g):[...points(c),...nearPts(c)].sort((x,y)=>x.d-y.d),old=P.length?Math.floor(Date.now()/DAY)-P[0].d:0;range=old>90?366:old>30?90:30;if(!$('cd').open)$('cd').showModal();plot()}
function plot(){
  const c=cards.find(x=>x.id===shown);if(!c||!$('cd').open)return;
  const other=nearby(c);if(focus&&!other.some(o=>o.g===focus))focus=null;
  const mine=c.grader==='Raw'?'Not graded':c.grader+' '+c.grade,all=focus?nearPts(c,focus):points(c),x=focus?{v:recent(all)}:worth(c),lines=focus?{}:c,now=Math.floor(Date.now()/DAY),P=all.filter(p=>p.d>=now-range),NB=focus?[]:nearPts(c).filter(p=>p.d>=now-range),svg=$('plot');
  $('ct').textContent=c.name+(c.number?' #'+c.number:'');$('cg2').hidden=!other.length;$('cg2').replaceChildren(...[null,...other.map(o=>o.g)].map(g=>{const b=el('button',g||'Yours: '+mine);b.type='button';b.setAttribute('aria-pressed',focus===g);b.onclick=()=>chart(c,g);return b}));{const b=$('cg2').querySelector('[aria-pressed=true]'),w=$('cg2');if(b)w.scrollLeft=b.offsetLeft-w.offsetLeft-(w.clientWidth-b.offsetWidth)/2}for(const i of['cn2','cp','lf'])$(i).hidden=!!focus;
  $('cu').textContent=[focus?focus+' sales, shown for comparison':mine,c.set,c.variety].filter(Boolean).join(', ');
  $('cv').textContent=x?usd(x.v):'No price yet';
  const last=P[P.length-1],t=move(moved(P));
  $('cw').textContent=!P.length?'No sales at this grade in this period.'+(NB.length?' The chart shows nearby grades instead.':''):[P.length===1?'1 sale':P.length+' sales',t&&(t==='steady'?'prices steady':t.slice(2)+' since the start of this period'),'last one '+usd(last.v)+' on '+iso(last.d)].filter(Boolean).join(', ');
  document.querySelectorAll('.seg button').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.d===range));
  /* What to draw: this grade's own sales, or up to three nearby grades when it has too few. */
  const few=P.length<3&&NB.length,pick=few?other.filter(o=>NB.some(p=>p.g===o.g)).sort((a,b)=>b.n-a.n).slice(0,3).sort((a,b)=>other.indexOf(a)-other.indexOf(b)):[];
  const sets=few?pick.map((o,i)=>({n:o.g,c:'var(--c'+(i+1)+')',P:NB.filter(p=>p.g===o.g)})):P.length?[{n:focus||mine,c:'var(--c1)',P}]:[];if(few&&P.length)sets.push({n:'Yours: '+mine,c:'var(--ink)',P});
  const W=svg.clientWidth||340,H=svg.clientHeight||260,L=52,R=few?14:20,T=18,B=30,every=sets.flatMap(s=>s.P.map(p=>({...p,n:s.n,c:s.c}))).sort((a,b)=>a.d-b.d),V=every.map(p=>p.v).sort((a,b)=>a-b);
  $('go').replaceChildren(...searches(c,focus).map(([t,u])=>{const a=el('a',t,'btn');a.href=u;a.target='_blank';a.rel='noopener';return a}));$('gow').hidden=!$('go').children.length;
  svg.replaceChildren();svg.setAttribute('viewBox',`0 0 ${W} ${H}`);const add=draws(svg);
  /* A few freak sales must not squash everything else: they are marked at the top edge. */
  const q9=V[Math.floor(V.length*.94)]||0,cap=V.length>11&&V[V.length-1]>q9*1.5?q9*1.12:Infinity,seen=few?sets.flatMap(s=>(s.P.length>3?trend(s.P,now-range,now,range>100?12:8):s.P).map(p=>p.v)):V,big=Math.max(0,...seen.filter(v=>v<=cap)),far=big&&lines.ask!=null&&lines.ask>big*1.8;
  const marks=[[far?null:lines.ask,'Asking'],[lines.paid!=null&&big&&lines.paid>big*1.8?null:lines.paid,'Paid']].filter(m=>m[0]!=null);
  let top=Math.max(1,big,...marks.map(m=>m[0]))*1.03;const st=[1,2,2.5,5,10].map(m=>m*10**Math.floor(Math.log10(top/3))).find(s=>top/s<=5.2)||top/3;top=Math.ceil(top/st)*st;
  const X=d=>L+(W-L-R)*(d-now+range)/range,Y=v=>T+(H-T-B)*(1-Math.min(v,top)/top),short=v=>'$'+(v>=1000?(v/1000).toFixed(v%1000?1:0)+'k':v%1?v.toFixed(1):v);
  for(let v=0;v<=top+1e-9;v+=st){add('line',{x1:L,x2:W-R,y1:Y(v),y2:Y(v),stroke:'var(--line)'});add('text',{x:L-8,y:Y(v)+5,'text-anchor':'end'},short(+v.toFixed(2)))}
  {const from=new Date((now-range)*DAY),tick=(d,tx)=>{const x=X(d);if(x>L+8&&x<W-R-8)add('text',{x,y:H-7,'text-anchor':'middle'},tx)};
    if(range>40)for(let m=1,step=range>100?(W>560?1:2):1;m<14;m+=step){const u=Date.UTC(from.getUTCFullYear(),from.getUTCMonth()+m,1);tick(u/DAY,new Date(u).toLocaleDateString('en-US',{month:'short',timeZone:'UTC'}))}
    else for(let d=now-25;d<=now;d+=10)tick(d,new Date(d*DAY).toLocaleDateString('en-US',{month:'short',day:'numeric',timeZone:'UTC'}))}
  for(const[v,n]of marks){add('line',{x1:L,x2:W-R,y1:Y(v),y2:Y(v),stroke:'var(--mute)','stroke-width':1.5,'stroke-dasharray':n==='Paid'?'2 5':'7 5'});add('text',{x:L+6,y:Y(v)-6,class:'on'},n+' '+usd(v))}
  const ends=[];
  for(const s of sets){const solo=sets.length===1,line=s.P.length>3?trend(s.P,now-range,now,range>100?12:8).map(p=>({x:X(p.d),y:Y(p.v)})):[];
    if(line.length>1&&solo)add('path',{d:curve(line)+'L'+line[line.length-1].x+' '+Y(0)+'L'+line[0].x+' '+Y(0)+'Z',fill:s.c,opacity:.12});
    if(solo||line.length<2)for(const p of s.P){const o=line.length>1;if(p.v>top)add('path',{d:`M${X(p.d)-5} ${T-3}h10l-5 -8z`,fill:s.c,opacity:.6});else add('circle',{cx:X(p.d),cy:Y(p.v),r:o?4:5.5,fill:p.s==='You'?'var(--c2)':s.c,opacity:o&&p.s!=='You'?.35:1})}
    if(line.length>1){add('path',{d:curve(line),fill:'none',stroke:s.c,'stroke-width':3,'stroke-linecap':'round','stroke-linejoin':'round'});const e=line[line.length-1];add('circle',{cx:e.x,cy:e.y,r:6,fill:s.c,stroke:'var(--bg)','stroke-width':2});ends.push(e)}}
  if(!sets.length)add('text',{x:L+(W-L-R)/2,y:H/2,'text-anchor':'middle'},c.grader==='Raw'?'Add prices you see to track this card':'New sales will appear here');
  const over=every.filter(p=>p.v>top).length,k=(col,tx,b)=>{const e=el('span'),i=el('i');i.style.background=col;e.append(i,tx);if(b)e.append(' ',el('b',b));return e};
  $('ck').replaceChildren(...(few?sets.map(s=>k(s.c,s.n,usd(recent(s.P)))):P.length>3?[el('span','Line: how the middle price moved. Faint dots: each sale.')]:[]),...(P.some(p=>p.s==='You')?[k('var(--c2)','Added by you')]:[]),...(over?[el('span','\u25b2 '+(over===1?'1 sale':over+' sales')+' above this chart, up to '+usd(V[V.length-1]))]:[]),...(far?[el('span','Your asking price, '+usd(lines.ask)+', is above this chart')]:[]));
  /* Touch or slide: the nearest sale is spelled out above the chart. */
  const g=add('g',{}),say2=p=>{g.replaceChildren();const out=$('cr');if(!p){out.replaceChildren(every.length?'Touch the chart to see each sale':'');return}
    const mk=draws(g),y=p.v>top?T-7:Y(p.v);mk('line',{x1:X(p.d),x2:X(p.d),y1:T-6,y2:H-B,stroke:'var(--ink)','stroke-width':1});mk('circle',{cx:X(p.d),cy:y,r:7,fill:p.c,stroke:'var(--ink)','stroke-width':2});
    out.replaceChildren(el('b',usd(p.v)),' '+[sets.length>1?p.n:'',iso(p.d),p.s==='You'?'added by you':p.s].filter(Boolean).join(', '))};
  let at=-1;const near=e=>{if(!every.length)return;const b=svg.getBoundingClientRect(),x=(e.clientX-b.left)*W/b.width,y=(e.clientY-b.top)*H/b.height;let m=1e9;every.forEach((p,i)=>{const n=Math.abs(X(p.d)-x)*3+Math.abs(Y(p.v)-y);if(n<m){m=n;at=i}});say2(every[at])};
  svg.onpointerdown=svg.onpointermove=near;svg.onkeydown=e=>{const s={ArrowRight:1,ArrowLeft:-1}[e.key];if(!s||!every.length)return;e.preventDefault();at=at<0?every.length-1:Math.min(every.length-1,Math.max(0,at+s));say2(every[at])};say2(null);
  const table=(id,h,rows,note)=>{const b=$(id);b.replaceChildren();if(!rows.length)return;b.append(el('div',h,'nm'));const u=el('ul');for(const[a,z,w]of rows){const li=el('li',null,'pick'),t=el('span',a);if(w!=null){const k=el('i');k.style.cssText='display:block;height:6px;border-radius:3px;margin-top:4px;background:var(--ink);width:'+Math.max(1,w*100)+'%';t.append(k)}li.append(t,el('b',z));u.append(li)}b.append(u);if(note)b.append(el('small',note))};
  const nb2=nearby(c).map(o=>o.v);table('cn2','Nearby grades, past year',nearby(c).map(o=>[o.g+', '+(o.n===1?'1 sale':o.n+' sales')+', last '+iso(o.d),usd(o.v)]),'Same card, up to one grade higher or lower. Prices are the middle of the 5 latest sales. For comparison only, not counted in your total.'+(nb2.length&&Math.max(...nb2)>Math.min(...nb2)*8?' These prices vary a lot, so some may be a different version.':''));
  const pp=pop(c);$('cp').replaceChildren(...(c.cp&&!pp?[el('div',cpLine(c),'nm'),el('small','Checked '+iso(Date.parse(c.cp.d)/DAY)+'.')]:c.psa?[el('div',psaLine(c),'nm'),el('small','Checked '+iso(Date.parse(c.psa.d)/DAY)+'.')]:[]));if(pp){for(const[i,v]of pp.p.v.entries()){const d=el('div');d.id='cp'+i;$('cp').append(d);const top=Math.max(1,...v.by.map(b=>b[1]));table('cp'+i,'CGC population: '+v.t.toLocaleString()+' graded',v.by.map(b=>[b[0],b[1].toLocaleString(),b[1]/top]),v.n+'. Checked '+iso(Date.parse(v.d)/DAY)+'.')}if(!pp.p.sure)$('cp').prepend(el('small',pp.p.v.length>1?'CGC lists more than one version and does not say which is which, so all possible matches are shown.':'This is the closest match in CGC\u2019s report. Check the version.','warn'))}
  /* Every sale with its title, so a wrong version can be spotted and taken out. */
  const mark=(id,out)=>{const no=new Set(c.not||[]),yes=new Set(c.keep||[]);out?(no.add(id),yes.delete(id)):(no.delete(id),yes.add(id));if(db)db.doc('cards/'+c.id).update({not:[...no],keep:[...yes]}).catch(()=>{$('cw').textContent='That was not saved. Try again.'})};
  const item=(p,why)=>{const li=el('li',null,'pick sale'),s=el('span'),u=/^\d{11,13}$/.test(p.id||'')?'https://www.ebay.com/itm/'+p.id:/^\d{7,10}$/.test(p.id||'')?'https://www.psacard.com/cert/'+p.id:'';
    s.append(el('span',iso(p.d)+', '+(p.s==='You'?'added by you':p.s)+(why?'. '+why:'')));if(p.t)s.append(el('small',p.t));if(u){const a=el('a',u.includes('ebay')?'View sold listing':'View PSA cert');a.href=u;a.target='_blank';a.rel='noopener';s.append(a)}
    li.append(s,el('b',usd(p.v)));const btn=(t,f)=>{const b=el('button',t);b.type='button';b.setAttribute('aria-label',t+': '+usd(p.v)+' on '+iso(p.d));b.onclick=f;li.append(b)};
    if(p.s==='You')btn('Remove',()=>saveLog(c,(c.log||[]).filter((_,i)=>i!==p.i)));else if(p.id)why?btn('Count it',()=>mark(p.id,false)):btn('Not mine',()=>mark(p.id,true));return li};
  const two=focus?null:split(clean(c).good),L0=focus?[]:clean(c).left.filter(x=>x.r[0]>=now-range).reverse(),rows=all.filter(p=>p.d>=now-range).reverse();
  $('ll').replaceChildren(...(two?[el('li','These sales fall into two price groups, about '+usd(two[0])+' and '+usd(two[1])+'. That often means two versions, so check the titles.','note')]:[]),...rows.slice(0,20).map(p=>item(p)),...(L0.length?[el('li','Left out','nm'),...L0.slice(0,20).map(({r,why})=>item({d:r[0],v:r[1],s:r[2],id:r[3],t:r[4]},why))]:[]));
}
const saveLog=(c,log)=>db?db.doc('cards/'+c.id).update({log}).catch(()=>{$('cw').textContent='That was not saved. Try again.'}):0;
$('lf').onsubmit=e=>{e.preventDefault();const c=cards.find(x=>x.id===shown),v=parseFloat($('lp').value.replace(/[$,]/g,'')),d=Math.floor(Date.parse($('ld').value+'T00:00:00Z')/DAY);if(!c||!(v>=0)||!d)return;$('lp').value='';saveLog(c,[...(c.log||[]),{d,v}])};
document.querySelector('.seg').onclick=e=>{if(e.target.dataset.d){range=+e.target.dataset.d;plot()}};
$('cc').onclick=()=>$('cd').close();const ro=new ResizeObserver(()=>plot());ro.observe($('plot'));

$('hand').onclick=()=>open(null);$('q').oninput=draw;$('sort').onchange=draw;
$('csv').onclick=async()=>{const h=['Name','Number','Set','Year','Version','Language','Grader','Grade','Pristine','Cert','Paid','Value','Value from','Asking price','On eBay','Listing'],q=v=>{v=String(v??'');if(/^[=+\-@]/.test(v))v="'"+v;return'"'+v.replace(/"/g,'""')+'"'};
  const rows=cards.filter(c=>!c.sold).map(c=>{const x=worth(c);return[c.name,c.number,c.set,c.year,c.variety,c.lang,c.grader,c.grade,c.pristine?'Yes':'',c.cert,c.paid,x&&x.v,x&&x.why,c.ask,onEbay(c)?'Yes':'',link(c)].map(q).join(',')});
  try{await downloads.save({filename:'graded-cards.csv',data:h.map(q).join(',')+'\n'+rows.join('\n')})}catch(e){say('The spreadsheet was not saved.')}};

/* ---- start, once the lock is open ---- */
catchCards();addEventListener('hashchange',catchCards);
$('lockBtn').onclick=()=>Lock.lock();
Lock.ready.then(store=>{
  db=store;downloads={save:async f=>{const u=URL.createObjectURL(new Blob([f.data],{type:'text/csv'})),a=el('a');a.href=u;a.download=f.filename;a.click();setTimeout(()=>URL.revokeObjectURL(u),5000)}};
  store.watch(m=>{loaded=true;cards=Object.entries(m).map(([id,d])=>({...d,id}));for(const c of cards)if(c.pop&&!(extra.get(c.id)||{}).pop)extra.set(c.id,{...extra.get(c.id),pop:c.pop});draw();plot();sweep();sync();receive();if($('tx').open)taxes()},e=>{if(!loaded)$('sum').textContent='Your cards could not be loaded. '+(e.say||'Reload to try again.');else say(e.say||'')});
  fetch('../listings.json',{cache:'no-cache'}).then(r=>r.ok?r.json():{}).then(a=>{left=a.out||[];sweep()}).catch(()=>{});
  fetch('../shop.json',{cache:'no-cache'}).then(r=>r.ok?r.json():[]).then(a=>{shop=a;sync()}).catch(()=>{}).then(()=>{settled=true;receive()});
  store.prices().then(a=>{a=a.filter(p=>{if(p.x)extra.set(p.x,{...extra.get(p.x),...p});return !p.x});prices=a.filter(p=>!p.c);a.forEach(p=>{if(p.c){byCard.set(p.c,p);return}prep(p);const k=key(p),o=byKey.get(k);if(!o||p.n>o.n)byKey.set(k,p)});
    const d=a.reduce((m,p)=>p.d>m?p.d:m,'');$('src').textContent='Prices come from '+a.reduce((n,p)=>n+p.n,0).toLocaleString()+' real sales on Collector Crypt, Fanatics Collect and eBay, up to '+d+'. Typical value is the middle sale price, and one or two sales is only a rough guide.';draw()}).catch(()=>{$('src').textContent='The price list did not load. Reload the page to try again.'});
});
}
