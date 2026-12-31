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
function worth(c){
  if(c.manual!=null)return{v:c.manual,why:'Your own value'};
  const m=c.match&&(byKey.get(c.match)||c.last),w=byCard.get(c.id),p=w&&(!m||w.n>=m.n)?w:m;
  return p?{v:p.v,why:(p.n===1?'1 sale':p.n+' sales')+', last '+p.d,p}:null;
}
/* Cards that came from the eBay shop count as listed until you say otherwise. */
const onEbay=c=>c.listed??/^ebay-\d+$/.test(c.id||'');
const link=c=>!onEbay(c)?'':c.url||(/^ebay-\d+$/.test(c.id||'')?'https://www.ebay.com/itm/'+c.id.slice(5):'');
const certUrl=c=>!c.cert?'':c.grader==='PSA'?'https://www.psacard.com/cert/'+c.cert:c.grader==='CGC'?'https://www.cgccards.com/certlookup/'+c.cert+'/':'';
const nice=t=>t.replace(/\b[a-z]/g,m=>m.toUpperCase()).replace(/\b(Gx|Ex|Vmax|Vstar|Svp|Sr|Lr|Sv\d*)\b/g,m=>m.toUpperCase());

/* ---- nearby grades and CGC population: shown for comparison, never used as the value ---- */
/* Middle of the 5 latest sales, so an old spike does not hide where prices are now. */
const recent=a=>mid([...a].sort((x,y)=>x.d-y.d).slice(-5).map(p=>p.v));
const nearby=c=>{const m=new Map();for(const[d,v,,g]of(extra.get(c.id)||{}).near||[]){const o=m.get(g)||{g,p:[],d:0};o.p.push([d,v]);o.d=Math.max(o.d,d);m.set(g,o)}const n=o=>parseFloat(o.g.split(' ')[1])+(/Pristine/.test(o.g)?.1:0);return[...m.values()].map(o=>({...o,v:recent(o.p.map(([d,v])=>({d,v}))),n:o.p.length})).sort((a,b)=>n(a)-n(b)||a.g.localeCompare(b.g))};
const nearPts=(c,g)=>((extra.get(c.id)||{}).near||[]).filter(h=>!g||h[3]===g).map(h=>({d:h[0],v:h[1],s:h[2],g:h[3]})).sort((a,b)=>a.d-b.d);
/* A small chart of one other grade: each sale is a dot, over the past year. */
function tile(c,o){const b=el('button',null,'gt'),P=nearPts(c,o.g),now=Date.now()/864e5,V=P.map(p=>p.v),lo=Math.min(...V),hi=Math.max(...V),X=d=>3+92*Math.max(0,1-(now-d)/366),Y=v=>hi>lo?27-24*(v-lo)/(hi-lo):15,N='http://www.w3.org/2000/svg',s=document.createElementNS(N,'svg'),add=(n,a)=>{const e=document.createElementNS(N,n);for(const k in a)e.setAttribute(k,a[k]);s.append(e)};
  s.setAttribute('viewBox','0 0 98 30');s.setAttribute('aria-hidden','true');add('line',{x1:0,x2:98,y1:30,y2:30,stroke:'var(--line)'});
  if(P.length>2)add('path',{d:P.map((p,i)=>(i?'L':'M')+X(p.d).toFixed(1)+' '+Y(mid(P.slice(Math.max(0,i-4),i+1).map(q=>q.v))).toFixed(1)).join(''),fill:'none',stroke:'var(--ink)','stroke-width':1.8,'stroke-linejoin':'round'});
  for(const p of P)add('circle',{cx:X(p.d).toFixed(1),cy:Y(p.v).toFixed(1),r:P.length>20?1.6:2.4,fill:COL[p.s]||'#777'});
  b.append(o.g,el('b',usd(o.v)),el('span',o.n===1?'1 sale':o.n+' sales'),s);b.setAttribute('aria-label',o.g+', recently '+usd(o.v)+', '+(o.n===1?'1 sale':o.n+' sales')+'. Open chart');b.onclick=()=>chart(c,o.g);return b}
const gradeName=c=>c.grade==='10'?(c.pristine?'Pristine 10':'Gem Mint 10'):c.grade==='9.5'?'Mint+ 9.5':c.grade;
const span=a=>{const x=Math.min(...a),y=Math.max(...a);return x===y?x.toLocaleString():x.toLocaleString()+' to '+y.toLocaleString()};
function pop(c){const p=(extra.get(c.id)||{}).pop;if(!p)return null;
  const all=span(p.v.map(v=>v.t)),many=p.v.length>1;let line;
  if(c.grader==='CGC'){const g=gradeName(c),at=v=>c.grade==='Authentic'?v.a:(v.by.find(b=>b[0]===g)||[0,0])[1],num=b=>parseFloat(b.replace(/^\D+/,''))+({'Pristine 10':.1,'Perfect 10':.2}[b]||0),hi=v=>v.by.reduce((n,b)=>n+(num(b[0])>num(g)?b[1]:0),0);
    line='CGC pop: '+span(p.v.map(at))+' at '+(c.grade==='Authentic'?'Authentic':g)+(c.grade==='Authentic'?'':', '+span(p.v.map(hi))+' higher')+', '+all+' graded'}
  else line='CGC pop: '+all+' graded, '+span(p.v.map(v=>v.by.reduce((n,b)=>n+(/10$/.test(b[0])?b[1]:0),0)))+(' at 10');
  return{line:line+(p.sure?'':many?' (more than one version fits)':' (likely match)'),p}}

const psaLine=c=>'PSA pop: '+c.psa.at.toLocaleString()+' at '+c.grade+', '+c.psa.hi.toLocaleString()+' higher';

/* ---- list ---- */
let show='';
function draw(){
  const w=cards.map(c=>[c,worth(c)]),tot=w.reduce((a,[,x])=>a+(x?x.v:0),0),paid=w.filter(([c,x])=>c.paid!=null&&x),cost=paid.reduce((a,[c])=>a+c.paid,0),gain=paid.reduce((a,[c,x])=>a+x.v-c.paid,0),no=w.filter(x=>!x[1]).length,asks=cards.reduce((a,c)=>a+(onEbay(c)&&c.ask||0),0);
  $('total').textContent='$'+Math.round(tot).toLocaleString('en-US');
  if(!loaded)return;
  $('sum').textContent=cards.length?[cards.length+(cards.length===1?' card':' cards'),paid.length?usd(gain,true)+' on '+usd(cost)+' paid':'',no?no+' without a recorded sale price':'',asks?'listed for $'+Math.round(asks).toLocaleString('en-US'):''].filter(Boolean).join(', '):'Your collection, valued from real sales';
  const n=cards.filter(onEbay).length;$('flt').hidden=!cards.length;$('flt').replaceChildren(...[['','All '+cards.length],['on','On eBay '+n],['off','Not on eBay '+(cards.length-n)]].map(([k,t])=>{const b=el('button',t);b.setAttribute('aria-pressed',show===k);b.onclick=()=>{show=k;draw()};return b}));
  $('empty').hidden=!!cards.length;$('tools').hidden=!cards.length;$('csv').hidden=!cards.length||!downloads;
  const q=tok($('q').value),by=$('sort').value,val=x=>x[1]?x[1].v:-1,gn=x=>x[1]&&x[0].paid!=null?x[1].v-x[0].paid:-1e9;
  const rows=w.filter(([c])=>(!show||onEbay(c)===(show==='on'))&&q.every(t=>flat([c.name,c.set,c.number,c.year,c.grader,c.grade,c.variety,c.cert].join(' ')).includes(t)));
  rows.sort({new:(a,b)=>(b[0].added||'').localeCompare(a[0].added||''),val:(a,b)=>val(b)-val(a),gain:(a,b)=>gn(b)-gn(a),ask:(a,b)=>(b[0].ask??-1)-(a[0].ask??-1),name:(a,b)=>a[0].name.localeCompare(b[0].name),none:(a,b)=>(a[1]?1:0)-(b[1]?1:0)}[by]);
  $('list').replaceChildren(...rows.map(([c,x])=>{
    const li=el('li'),b=el('button',null,'card'),s=el('div',null,'slab '+c.grader),m=el('div'),v=el('div',x?usd(x.v):'No price','val');
    s.append(el('span',c.grader==='Raw'?'Raw':c.grader),el('b',c.grade==='Authentic'?'Auth':c.grade||'\u2013'));
    m.append(el('div',c.name+(c.number?' #'+c.number.replace(/^#/,''):''),'nm'),el('small',[c.year,c.set,c.variety,c.pristine?'Pristine':'',c.lang!=='English'?c.lang:''].filter(Boolean).join(', ')));
    const hint=!x&&!c.pending&&find(c).length;m.append(el('small',c.pending?c.note||'Waiting for card details':x?x.why:hint?'Possible match, tap to check':c.grader==='Raw'?'Not graded':'No recorded sales yet'));const nb=nearby(c),pp=pop(c);if(c.psa)m.append(el('small',psaLine(c)));if(pp)m.append(el('small',pp.line));if(onEbay(c))m.append(el('span','On eBay'+(c.ask!=null?', '+usd(c.ask):''),'tag'));else if(c.ask!=null)m.append(el('small','Asking '+usd(c.ask)));
    if(x&&c.paid!=null){const d=x.v-c.paid;v.append(el('small',usd(d,true),d>=0?'up':'down'))}
    b.append(s,m,v);b.onclick=()=>open(c);const k=el('button',null,'chart');k.setAttribute('aria-label','Price chart for '+c.name);k.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4v16h16M8 15l4-5 3 3 5-7"/></svg>';k.onclick=()=>chart(c);li.className='item'+(onEbay(c)?' gold':'');li.append(b,k);if(nb.length){const t=el('div',null,'gs');t.setAttribute('role','group');t.setAttribute('aria-label','Other grades of '+c.name);t.append(...nb.map(o=>tile(c,o)));li.append(t)}return li}));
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
  $('dn').replaceChildren(...(note?[el('p',note,'warn')]:[]));for(const[u,x]of c?[[link(c),'Open the eBay listing'],[certUrl(c),'Look up this cert at '+c.grader]]:[])if(/^https:\/\/www\.(ebay|psacard|cgccards)\.com\//.test(u)){const a=el('a',x);a.href=u;a.target='_blank';a.rel='noopener';a.style.cssText='color:inherit;display:block;padding:8px 0';$('dn').append(a)}hits();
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
  const same=cur&&cur.cert===c.cert&&cur.grader===c.grader,d={...(same&&cur.psa&&cur.grade===c.grade?{psa:cur.psa}:{}),...(same&&cur.pop?{pop:cur.pop}:{}),...(cur&&cur.log?{log:cur.log}:{}),...c,match:chosen,last:p?{v:p.v,n:p.n,d:p.d}:chosen&&cur&&cur.last||null,added:cur&&cur.id?cur.added||'':new Date().toISOString()};
  $('save').disabled=true;
  try{await db.doc('cards/'+id).set(d);say('Saved '+c.name+'.');next()}catch(x){$('dn').replaceChildren(el('p','That did not save. Check your connection and try again.','warn'));$('dlg').scrollTop=0}
  $('save').disabled=false;
};
$('cancel').onclick=next;
$('del').onclick=async()=>{const c=cur,{id,...d}=c;try{await db.doc('cards/'+id).delete();next();say('Removed '+c.name+'.',['Undo',()=>db.doc('cards/'+id).set(d).then(()=>say('Restored '+c.name+'.'),()=>say('Could not restore it.'))])}catch(x){say('That card was not removed. Try again.')}};

/* ---- the owner's public eBay shop, with cert numbers read from each listing's photos ---- */
let shop=[];
const bare=s=>String(s||'').replace(/\D/g,'').replace(/^0+/,'');
/* An exact number is a match. A printed number that is one digit off is only a suggestion. */
function listing(cert,grader){const n=bare(cert);if(n.length<6)return null;
  const same=shop.filter(x=>[...x.sure,...x.read].some(v=>bare(v)===n)),hit=same.find(x=>x.g===grader)||same[0];if(hit)return{x:hit,sure:true};
  const near=v=>{v=bare(v);if(v.length===n.length)return[...v].filter((d,i)=>d!==n[i]).length===1;const[a,b]=v.length<n.length?[v,n]:[n,v];return b.length-a.length===1&&b.includes(a)};
  const m=shop.filter(x=>x.g===grader&&!x.sure.length&&x.read.some(near));return m.length===1?{x:m[0],sure:false}:null}
const owned=x=>cards.find(c=>c.id==='ebay-'+x.id||(c.url||'').endsWith('/itm/'+x.id));
const itm=x=>'https://www.ebay.com/itm/'+x.id;
/* Cards listed on eBay after they were added get flagged the next time the page opens. */
let synced=false;
function sync(){if(synced||!loaded||!shop.length||!db)return;synced=true;const ch=[],twins=[];
  for(const c of cards){if(!c.cert)continue;const m=listing(c.cert,c.grader),e=m&&m.sure&&m.x.g===c.grader&&owned(m.x);
    /* The same slab was scanned before its listing was known: keep one card. */
    if(e&&e.id!==c.id&&c.id.startsWith('cert-')&&(!e.cert||bare(e.cert)===bare(c.cert))){twins.push([c.id,e.id]);continue}
    if(onEbay(c))continue;if(m&&m.sure&&m.x.g===c.grader&&m.x.id!==c.skip&&!owned(m.x))ch.push([c.id,{listed:true,url:itm(m.x),...(c.ask==null&&m.x.p?{ask:m.x.p}:{})}])}
  if(twins.length)db.combine(twins).then(()=>say(twins.length===1?'1 scanned card was combined with its eBay listing.':twins.length+' scanned cards were combined with their eBay listings.'),()=>{synced=false});
  if(ch.length)db.patch('Mark cards found on eBay',ch).then(()=>say(ch.length===1?'1 card was found in your eBay shop and marked.':ch.length+' cards were found in your eBay shop and marked.'),()=>{synced=false})}

/* ---- add by cert number: typed in or scanned ---- */
const row=(g,n,on,info)=>{const d=el('div',null,'cr'),s=el('select'),i=el('input'),x=el('button','\u00d7');for(const v of['PSA','CGC','BGS','SGC'])s.append(el('option',v));s.value=g||'PSA';s.setAttribute('aria-label','Graded by');i.value=n||'';i.inputMode='numeric';i.setAttribute('aria-label','Cert number');i.placeholder='Cert number';x.type='button';x.setAttribute('aria-label','Remove this number');x.onclick=()=>{d.remove();if(!$('crs').children.length)$('ce').close()};const l=el('label',null,'check'),k=el('input');k.type='checkbox';k.checked=!!on;l.append(k,'Listed on eBay');const o=el('small');o.className='shopnote';d.info=info;if(info)d.append(el('div',(info.name||'Name not read')+(info.number?' #'+info.number:'')+', '+[info.year,info.set,info.variety,info.grade&&'grade '+info.grade+(info.pristine?' Pristine':'')].filter(Boolean).join(', '),'shopnote'));d.append(s,i,x,l,o);
  const look=()=>{const m=listing(i.value,s.value),e=m&&owned(m.x),done=cards.find(c=>c.grader===s.value&&c.cert&&bare(c.cert)===bare(i.value));d.hit=m&&m.sure?m.x:null;
    if(m&&m.sure){if(m.x.g&&m.x.g!==s.value)s.value=m.x.g;k.checked=true;o.textContent='Found in your eBay shop: '+m.x.t+(m.x.p?', '+usd(m.x.p):'')+'.'+(e?bare(e.cert)===bare(i.value)?' Already in your inventory.':' It is in your inventory, so this adds the cert number to that card.':'')}
    else{if(d.auto)k.checked=!!on;o.textContent=done?done.pending&&info?'This fills in the details that are missing.':'Already in your inventory.':m?'Might be your listing: '+m.x.t+'. Its photo was hard to read, so tick the box if it is the same card.':shop.length&&bare(i.value).length>6?'Not found in your eBay shop.':''}
    d.auto=!!d.hit};i.oninput=look;s.onchange=look;look();return d};
function check(list,note){$('ch').textContent=note||'Type the number printed on the label. PSA and CGC cards fill in on their own within a few minutes.';$('crs').replaceChildren(...(list.length?list:[{}]).map(c=>row(c.grader,c.cert,false,c.info)));if(!$('ce').open)$('ce').showModal();if(!list.length)$('crs').querySelector('input').focus()}
$('byCert').onclick=()=>check([]);$('cmore').onclick=()=>$('crs').append(row($('crs').lastElementChild?.querySelector('select').value));$('cx').onclick=()=>$('ce').close();
$('cf').onsubmit=async e=>{e.preventDefault();
  const n=[...$('crs').children].map(d=>({grader:d.querySelector('select').value,cert:d.querySelector('input').value.replace(/\D/g,''),listed:d.querySelector('[type=checkbox]').checked,hit:d.hit,info:d.info})).filter(c=>c.cert||c.info);
  if(!n.length||n.some(c=>c.cert.length<6||c.cert.length>14)){$('ch').textContent='Check the number. It should have 6 to 14 digits.';return}
  /* Cards read by Claude arrive with their details, so they need no lookup. */
  const full=n.filter(c=>{if(!c.info||!c.info.name)return false;const e=c.hit&&owned(c.hit);if(e&&!e.pending)return false;const old=cards.find(x=>x.grader===c.grader&&bare(x.cert)===bare(c.cert));if(old&&!old.pending)return false;c.done=true;c.old=old;return true});
  const link2=n.filter(c=>{const e=c.hit&&owned(c.hit);if(!e||bare(e.cert)===bare(c.cert))return false;c.own=e;return true}),have=c=>cards.some(x=>x.grader===c.grader&&bare(x.cert)===bare(c.cert)),seen=new Set(),fresh=n.filter(c=>{const k=c.grader+c.cert;if(c.done||c.own||have(c)||seen.has(k))return false;seen.add(k);return true}),auto=fresh.filter(c=>c.grader==='PSA'||c.grader==='CGC'),hand=fresh.filter(c=>!auto.includes(c)),dup=n.length-fresh.length-link2.length-full.length;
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
const COL={eBay:'#e0318c',Fanatics:'#1f6bff','Collector Crypt':'#12936a',You:'#c77700'};
const mid=a=>{const s=[...a].sort((x,y)=>x-y),n=s.length;return n%2?s[(n-1)/2]:(s[n/2-1]+s[n/2])/2};
function points(c){const x=worth({...c,manual:null}),p=x&&x.p,own=(c.log||[]).map((l,i)=>({d:l.d,v:l.v,s:'You',i}));
  return[...(p&&p.h||[]).map(h=>({d:h[0],v:h[1],s:h[2]||p.s})),...own].sort((a,b)=>a.d-b.d)}
function chart(c,g){shown=c.id;focus=g||null;$('ld').value=new Date(Date.now()-new Date().getTimezoneOffset()*6e4).toISOString().slice(0,10);$('lp').value='';const P=g?nearPts(c,g):[...points(c),...nearPts(c)].sort((x,y)=>x.d-y.d),old=P.length?Math.floor(Date.now()/DAY)-P[0].d:0;range=old>90?366:old>30?90:30;if(!$('cd').open)$('cd').showModal();plot()}
function plot(){
  const c=cards.find(x=>x.id===shown);if(!c||!$('cd').open)return;
  const other=nearby(c);if(focus&&!other.some(o=>o.g===focus))focus=null;
  const mine=c.grader==='Raw'?'Not graded':c.grader+' '+c.grade,all=focus?nearPts(c,focus):points(c),x=focus?{v:recent(all)}:worth(c),lines=focus?{}:c,now=Math.floor(Date.now()/DAY),P=all.filter(p=>p.d>=now-range),NB=focus?[]:nearPts(c).filter(p=>p.d>=now-range),svg=$('plot'),NS='http://www.w3.org/2000/svg';
  $('ct').textContent=c.name+(c.number?' #'+c.number:'');$('cg2').hidden=!other.length;$('cg2').replaceChildren(...[null,...other.map(o=>o.g)].map(g=>{const b=el('button',g||'Yours: '+mine);b.type='button';b.setAttribute('aria-pressed',focus===g);b.onclick=()=>chart(c,g);return b}));{const b=$('cg2').querySelector('[aria-pressed=true]'),w=$('cg2');if(b)w.scrollLeft=b.offsetLeft-w.offsetLeft-(w.clientWidth-b.offsetWidth)/2}for(const i of['cn2','cp','lf'])$(i).hidden=!!focus;
  $('cu').textContent=[focus?focus+' sales, shown for comparison':mine,c.set,c.variety].filter(Boolean).join(', ');
  $('cv').textContent=x?usd(x.v):'No price yet';
  const last=P[P.length-1],half=now-range/2,a=P.filter(p=>p.d<half).map(p=>p.v),b=P.filter(p=>p.d>=half).map(p=>p.v),t=a.length>1&&b.length>1?mid(b)/mid(a)-1:null;
  $('cw').textContent=!P.length?'No sales recorded at this grade in this period.'+(NB.length?' Open circles are nearby grades.':''):[P.length===1?'1 price':P.length+' prices','latest '+usd(last.v)+' on '+iso(last.d),t!=null?(t>=0?'up ':'down ')+Math.abs(t*100).toFixed(0)+'% from the first half of this period to the second':''].filter(Boolean).join(', ');
  document.querySelectorAll('.seg button').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.d===range));
  const W=svg.clientWidth||340,H=svg.clientHeight||260,L=54,R=12,T=14,B=30,vals=[...P.map(p=>p.v),...NB.map(p=>p.v),...(lines.ask!=null?[lines.ask]:[]),...(lines.paid!=null?[lines.paid]:[])];
  svg.replaceChildren();svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
  const add=(n,o,tx)=>{const e=document.createElementNS(NS,n);for(const k in o)e.setAttribute(k,o[k]);if(tx!=null)e.textContent=tx;svg.append(e);return e};
  const far=P.length+NB.length&&lines.ask!=null&&lines.ask>Math.max(...[...P,...NB].map(p=>p.v))*3,V=far?vals.filter(v=>v!==lines.ask):vals;
  let top=Math.max(1,...V)*1.12;const st=[1,2,2.5,5,10].map(m=>m*10**Math.floor(Math.log10(top/3))).find(s=>top/s<=4.5)||top/3;top=Math.ceil(top/st)*st;
  const X=d=>L+(W-L-R)*(d-now+range)/range,Y=v=>T+(H-T-B)*(1-v/top),short=v=>'$'+(v>=1000?(v/1000).toFixed(v%1000?1:0)+'k':v%1?v.toFixed(1):v);
  for(let v=0;v<=top+1e-9;v+=st){add('line',{x1:L,x2:W-R,y1:Y(v),y2:Y(v),stroke:'var(--line)'});add('text',{x:L-8,y:Y(v)+4,'text-anchor':'end'},short(+v.toFixed(2)))}
  for(const[f,an]of[[0,'start'],[.5,'middle'],[1,'end']]){const d=Math.round(now-range+range*f);add('text',{x:X(d),y:H-8,'text-anchor':an},new Date(d*DAY).toLocaleDateString('en-US',{month:'short',day:'numeric',timeZone:'UTC'}))}
  for(const[v,n]of[[far?null:lines.ask,'Asking'],[lines.paid,'Paid']])if(v!=null){add('line',{x1:L,x2:W-R,y1:Y(v),y2:Y(v),stroke:'var(--ink)','stroke-width':1.5,'stroke-dasharray':n==='Paid'?'2 5':'7 5'});add('text',{x:W-R,y:Y(v)-6,'text-anchor':'end'},n+' '+usd(v))}
  if(P.length>2)add('path',{d:P.map((p,i)=>(i?'L':'M')+X(p.d).toFixed(1)+' '+Y(mid(P.slice(Math.max(0,i-4),i+1).map(q=>q.v))).toFixed(1)).join(''),fill:'none',stroke:'var(--ink)','stroke-width':2.5,'stroke-linejoin':'round'});
  for(const p of P){const e=add('circle',{cx:X(p.d),cy:Y(p.v),r:5.5,fill:COL[p.s]||'#777',stroke:'var(--bg)','stroke-width':1.5});const tt=document.createElementNS(NS,'title');tt.textContent=usd(p.v)+', '+iso(p.d)+', '+p.s;e.append(tt)}
  for(const p of NB){const e=add('circle',{cx:X(p.d),cy:Y(p.v),r:5,fill:'var(--bg)',stroke:COL[p.s]||'#777','stroke-width':2.5});const tt=document.createElementNS(NS,'title');tt.textContent=p.g+', '+usd(p.v)+', '+iso(p.d)+', '+p.s;e.append(tt)}
  if(!P.length&&!NB.length)add('text',{x:L+(W-L-R)/2,y:H/2,'text-anchor':'middle'},c.grader==='Raw'?'Add prices you see to track this card':'New sales will appear here');
  $('ck').replaceChildren(...[...new Set(P.map(p=>p.s))].map(s=>{const k=el('span'),i=el('i');i.style.background=COL[s]||'#777';k.append(i,s==='You'?'Added by you':s+' sale');return k}),...(NB.length?[el('span','Open circles: nearby grades')]:[]),...(P.length>2?[el('span','Line: middle of the last 5 prices')]:[]),...(far?[el('span','Asking price '+usd(lines.ask)+' is above this chart')]:[]));
  const table=(id,h,rows,note)=>{const b=$(id);b.replaceChildren();if(!rows.length)return;b.append(el('div',h,'nm'));const u=el('ul');for(const[a,z,w]of rows){const li=el('li',null,'pick'),t=el('span',a);if(w!=null){const k=el('i');k.style.cssText='display:block;height:6px;border-radius:3px;margin-top:4px;background:var(--ink);width:'+Math.max(1,w*100)+'%';t.append(k)}li.append(t,el('b',z));u.append(li)}b.append(u);if(note)b.append(el('small',note))};
  const nb2=nearby(c).map(o=>o.v);table('cn2','Nearby grades, past year',nearby(c).map(o=>[o.g+', '+(o.n===1?'1 sale':o.n+' sales')+', last '+iso(o.d),usd(o.v)]),'Same card, up to one grade higher or lower. Prices are the middle of the 5 latest sales. For comparison only, not counted in your total.'+(nb2.length&&Math.max(...nb2)>Math.min(...nb2)*8?' These prices vary a lot, so some may be a different version.':''));
  const pp=pop(c);$('cp').replaceChildren(...(c.psa?[el('div',psaLine(c),'nm'),el('small','Checked '+iso(Date.parse(c.psa.d)/DAY)+'.')]:[]));if(pp){for(const[i,v]of pp.p.v.entries()){const d=el('div');d.id='cp'+i;$('cp').append(d);const top=Math.max(1,...v.by.map(b=>b[1]));table('cp'+i,'CGC population: '+v.t.toLocaleString()+' graded',v.by.map(b=>[b[0],b[1].toLocaleString(),b[1]/top]),v.n+'. Checked '+iso(Date.parse(v.d)/DAY)+'.')}if(!pp.p.sure)$('cp').prepend(el('small',pp.p.v.length>1?'CGC lists more than one version and does not say which is which, so all possible matches are shown.':'This is the closest match in CGC\u2019s report. Check the version.','warn'))}
  const rows=all.filter(p=>p.d>=now-range).reverse().slice(0,12);
  $('ll').replaceChildren(...rows.map(p=>{const li=el('li',null,'pick'),s=el('span',iso(p.d)+', '+(p.s==='You'?'added by you':p.s));li.append(s,el('b',usd(p.v)));if(p.s==='You'){const b=el('button','Remove');b.style.minHeight='44px';b.onclick=()=>saveLog(c,(c.log||[]).filter((_,i)=>i!==p.i));li.append(b)}return li}));
}
const saveLog=(c,log)=>db?db.doc('cards/'+c.id).update({log}).catch(()=>{$('cw').textContent='That was not saved. Try again.'}):0;
$('lf').onsubmit=e=>{e.preventDefault();const c=cards.find(x=>x.id===shown),v=parseFloat($('lp').value.replace(/[$,]/g,'')),d=Math.floor(Date.parse($('ld').value+'T00:00:00Z')/DAY);if(!c||!(v>=0)||!d)return;$('lp').value='';saveLog(c,[...(c.log||[]),{d,v}])};
document.querySelector('.seg').onclick=e=>{if(e.target.dataset.d){range=+e.target.dataset.d;plot()}};
$('cc').onclick=()=>$('cd').close();const ro=new ResizeObserver(()=>plot());ro.observe($('plot'));

$('hand').onclick=()=>open(null);$('q').oninput=draw;$('sort').onchange=draw;
$('csv').onclick=async()=>{const h=['Name','Number','Set','Year','Version','Language','Grader','Grade','Pristine','Cert','Paid','Value','Value from','Asking price','On eBay','Listing'],q=v=>{v=String(v??'');if(/^[=+\-@]/.test(v))v="'"+v;return'"'+v.replace(/"/g,'""')+'"'};
  const rows=cards.map(c=>{const x=worth(c);return[c.name,c.number,c.set,c.year,c.variety,c.lang,c.grader,c.grade,c.pristine?'Yes':'',c.cert,c.paid,x&&x.v,x&&x.why,c.ask,onEbay(c)?'Yes':'',link(c)].map(q).join(',')});
  try{await downloads.save({filename:'graded-cards.csv',data:h.map(q).join(',')+'\n'+rows.join('\n')})}catch(e){say('The spreadsheet was not saved.')}};

/* ---- start, once the lock is open ---- */
catchCards();addEventListener('hashchange',catchCards);
$('lockBtn').onclick=()=>Lock.lock();
Lock.ready.then(store=>{
  db=store;downloads={save:async f=>{const u=URL.createObjectURL(new Blob([f.data],{type:'text/csv'})),a=el('a');a.href=u;a.download=f.filename;a.click();setTimeout(()=>URL.revokeObjectURL(u),5000)}};
  store.watch(m=>{loaded=true;cards=Object.entries(m).map(([id,d])=>({...d,id}));for(const c of cards)if(c.pop&&!(extra.get(c.id)||{}).pop)extra.set(c.id,{...extra.get(c.id),pop:c.pop});draw();plot();sync();receive()},e=>{if(!loaded)$('sum').textContent='Your cards could not be loaded. '+(e.say||'Reload to try again.');else say(e.say||'')});
  fetch('../shop.json',{cache:'no-cache'}).then(r=>r.ok?r.json():[]).then(a=>{shop=a;sync()}).catch(()=>{}).then(()=>{settled=true;receive()});
  store.prices().then(a=>{a=a.filter(p=>{if(p.x)extra.set(p.x,{...extra.get(p.x),...p});return !p.x});prices=a.filter(p=>!p.c);a.forEach(p=>{if(p.c){byCard.set(p.c,p);return}prep(p);const k=key(p),o=byKey.get(k);if(!o||p.n>o.n)byKey.set(k,p)});
    const d=a.reduce((m,p)=>p.d>m?p.d:m,'');$('src').textContent='Prices come from '+a.reduce((n,p)=>n+p.n,0).toLocaleString()+' real sales on Collector Crypt, Fanatics Collect and eBay, up to '+d+'. Typical value is the middle sale price, and one or two sales is only a rough guide.';draw()}).catch(()=>{$('src').textContent='The price list did not load. Reload the page to try again.'});
});
}
