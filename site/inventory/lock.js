'use strict';
/* The lock, and the only code that talks to the private repository.
   The device key is a GitHub token limited to that repository. It is kept in this
   browser encrypted with the password (PBKDF2, then AES-GCM), and only held in
   memory while the page is unlocked. Nothing in this file is secret. */
const Lock=(()=>{
const REPO='https://api.github.com/repos/achubu/Inventory',BOX='inventory-key-1',TURNS=600000,IDLE=15*6e4,AWAY=5*6e4;
const $=i=>document.getElementById(i),enc=new TextEncoder,dec=new TextDecoder;
const b64=a=>{let s='';for(const x of new Uint8Array(a))s+=String.fromCharCode(x);return btoa(s)},un=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
let token='',open;const ready=new Promise(r=>open=r);
const fail=(say,o)=>Object.assign(new Error(say),{say},o);
const box=()=>{try{return JSON.parse(localStorage.getItem(BOX))}catch{return null}};
async function keyFrom(pw,salt,turns){const k=await crypto.subtle.importKey('raw',enc.encode(pw.normalize('NFKC')),'PBKDF2',false,['deriveKey']);
  return crypto.subtle.deriveKey({name:'PBKDF2',hash:'SHA-256',salt,iterations:turns},k,{name:'AES-GCM',length:256},false,['encrypt','decrypt'])}
async function seal(pw,text){const salt=crypto.getRandomValues(new Uint8Array(16)),iv=crypto.getRandomValues(new Uint8Array(12));
  return{salt:b64(salt),iv:b64(iv),turns:TURNS,data:b64(await crypto.subtle.encrypt({name:'AES-GCM',iv},await keyFrom(pw,salt,TURNS),enc.encode(text)))}}
const unseal=async(pw,b)=>dec.decode(await crypto.subtle.decrypt({name:'AES-GCM',iv:un(b.iv)},await keyFrom(pw,un(b.salt),b.turns),un(b.data)));

async function api(path,o={}){let r;
  try{r=await fetch(REPO+path,{...o,cache:'no-store',headers:{Accept:'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28',...o.headers,Authorization:'Bearer '+token}})}catch{throw fail('Check your connection and try again.')}
  if(r.ok)return r;
  if(r.status===401)throw fail('This device\u2019s key has expired or been removed. Lock the page and set the device up again.',{status:401});
  if(r.status===403||r.status===429)throw fail(r.headers.get('x-ratelimit-remaining')==='0'?'GitHub is limiting requests. Try again in an hour.':'This device\u2019s key is not allowed to do that.',{status:r.status});
  throw fail(r.status===404?'The key cannot see the Inventory repository.':'GitHub had a problem. Try again.',{status:r.status})}

/* cards.json, one line per card. Every save is a commit, so old versions can be recovered. */
let cards={},tell=()=>{},oops=()=>{},chain=Promise.resolve(),timer;
const pack=m=>'{\n'+Object.entries(m).map(([k,v])=>JSON.stringify(k)+': '+JSON.stringify(v)).join(',\n')+'\n}\n';
async function pull(){const f=await(await api('/contents/cards.json')).json();if(!f.content)throw fail('The card list is too large to load.');return{sha:f.sha,map:JSON.parse(dec.decode(un(f.content.replace(/\s/g,''))))}}
const show=m=>{cards=m;tell(m);clearTimeout(timer);if(Object.values(m).some(c=>c.pending&&!c.note))timer=setTimeout(refresh,30000)};
const refresh=()=>{if(token&&!document.hidden)chain=chain.then(async()=>show((await pull()).map)).catch(oops)};
/* change(map) runs on the newest copy, so two devices do not overwrite each other. */
function save(message,change){const p=chain.then(async()=>{for(let n=0;;n++){const{sha,map}=await pull();change(map);
    try{await api('/contents/cards.json',{method:'PUT',body:JSON.stringify({message,sha,content:b64(enc.encode(pack(map)))})});return show(map)}
    catch(e){if(n>3||e.status!==409)throw e;await new Promise(r=>setTimeout(r,400*(n+1)))}}});chain=p.catch(()=>{});return p}
/* ledger.json: eBay's own transactions and other costs, for the tax report. */
async function pullLedger(){let f;try{f=await(await api('/contents/ledger.json')).json()}catch(e){if(e.status===404)return{map:{}};throw e}
  const t=f.content?dec.decode(un(f.content.replace(/\s/g,''))):await(await api('/contents/ledger.json',{headers:{Accept:'application/vnd.github.raw+json'}})).text();return{sha:f.sha,map:JSON.parse(t)}}
function book(message,change){const p=chain.then(async()=>{for(let n=0;;n++){const{sha,map}=await pullLedger();change(map);
    try{await api('/contents/ledger.json',{method:'PUT',body:JSON.stringify({message,...(sha?{sha}:{}),content:b64(enc.encode(pack(map)))})});return map}
    catch(e){if(n>3||e.status!==409&&e.status!==422)throw e;await new Promise(r=>setTimeout(r,400*(n+1)))}}});chain=p.catch(()=>{});return p}
const store={
  ledger:async()=>(await pullLedger()).map,book,
  watch(f,g){tell=f;oops=g;refresh()},
  add:list=>save('Add cards [lookup]',m=>{for(const[id,d]of list)m[id]??=d}),
  fill:list=>save('Add scanned cards',m=>{for(const[id,d]of list){m[id]={...m[id],...d};delete m[id].pending;delete m[id].note}}),
  patch:(message,list)=>save(message,m=>{for(const[id,d]of list)if(m[id])Object.assign(m[id],d)}),
  /* Move a scanned card's own facts onto the listed card, then drop the double. */
  combine:list=>save('Combine scanned cards with their listings',m=>{for(const[from,to]of list){const a=m[from],b=m[to];if(!a||!b)continue;b.cert=a.cert;b.listed=true;for(const k of['paid','manual','log','pop','psa','sales','read','near','looked','cp'])if(b[k]==null&&a[k]!=null)b[k]=a[k];delete m[from]}}),
  doc:p=>{const id=p.split('/')[1];return{set:d=>save('Save a card',m=>{m[id]=d}),update:d=>save('Update a card',m=>{if(!m[id])throw fail('That card was removed.');Object.assign(m[id],d)}),delete:()=>save('Remove a card',m=>{delete m[id]})}},
  prices:async()=>(await api('/contents/prices.json?ref=prices',{headers:{Accept:'application/vnd.github.raw+json'}})).json()};

const err=t=>{$('lerr').textContent=t;$('lerr').hidden=!t};
function screen(){const b=box();$('lu').hidden=!b;$('ln').hidden=!!b;$('lmsg').textContent=b?'Enter your password to unlock it on this device.':'Set up this device to open your cards.'}
function lock(){token='';location.reload()}
function start(){err('');document.body.classList.remove('locked');$('lock').remove();open(store);
  let used=Date.now(),left=0;for(const e of['pointerdown','keydown','scroll'])addEventListener(e,()=>used=Date.now(),{passive:true,capture:true});
  setInterval(()=>{if(Date.now()-used>IDLE)lock()},20000);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)left=Date.now();else if(left&&Date.now()-left>AWAY)lock();else refresh()})}
if(self!==top){$('lmsg').textContent='Open this page in its own tab.'}
else if(!self.crypto||!crypto.subtle){$('lmsg').textContent='This browser is too old for the lock.'}
else{
  $('lmk').href='https://github.com/settings/personal-access-tokens/new?name='+encodeURIComponent('Inventory on '+(/Android/.test(navigator.userAgent)?'Android phone':/iPhone/.test(navigator.userAgent)?'iPhone':'computer'))+'&description='+encodeURIComponent('Opens My inventory')+'&target_name=achubu&expires_in=365&contents=write';
  screen();let tries=0;
  $('lu').onsubmit=async e=>{e.preventDefault();$('lgo').disabled=true;err('');
    try{token=await unseal($('lpw').value,box())}catch{tries++;await new Promise(r=>setTimeout(r,Math.min(30000,500*2**Math.max(0,tries-3))));err('That password is not right.');$('lgo').disabled=false;$('lpw').select();return}
    $('lpw').value='';
    try{await api('')}catch(x){token='';err(x.status===401?'This device\u2019s key has expired or been removed. Set this device up again with a new one.':x.say);$('lgo').disabled=false;return}
    start()};
  $('lfg').onclick=()=>{if($('lfg').dataset.sure){localStorage.removeItem(BOX);err('');screen()}else{$('lfg').dataset.sure=1;$('lfg').textContent='Tap again to remove the saved key from this device'}};
  $('ln').onsubmit=async e=>{e.preventDefault();const k=$('lk').value.trim(),pw=$('l1').value;err('');
    if(!/^github_pat_\w{20,}$/.test(k))return err('That is not the right kind of key. It should start with github_pat_.');
    if(pw!==$('l2').value)return err('The two passwords are different.');
    $('lset').disabled=true;token=k;
    try{const r=await(await api('')).json();if(!r.private)throw fail('The Inventory repository is public. Make it private first.');
      const f=await pull();await api('/contents/cards.json',{method:'PUT',body:JSON.stringify({message:'Check a new device',sha:f.sha,content:b64(enc.encode(pack(f.map)))})}).catch(x=>{if(x.status!==409)throw x.status===403||x.status===404?fail('This key can read but not save. Give it Contents: Read and write.'):x});
      localStorage.setItem(BOX,JSON.stringify(await seal(pw,k)));for(const i of['lk','l1','l2'])$(i).value='';start()}
    catch(x){token='';err(x.status===401?'GitHub did not accept that key. Copy it again.':x.say||'This browser could not store the key.')}
    if(!token)$('lset').disabled=false}}
return{ready,lock}})();
