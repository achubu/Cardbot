'use strict';
/* Finds cert numbers on slab labels. Everything runs on this device. */
const Scan=(()=>{
const $=i=>document.getElementById(i),SITES=[[/psacard\.com/i,'PSA'],[/cgc(cards|comics|grading)?\.com|cgc-/i,'CGC'],[/beckett/i,'BGS'],[/sgc(card)?\.|gosgc/i,'SGC']];
const load=src=>new Promise((r,j)=>{const s=document.createElement('script');s.src=src;s.onload=r;s.onerror=()=>j(Error('load'));document.head.append(s)});
const guess=n=>n.length>=11||n.length===10&&n[0]!=='0'?'CGC':n.length===10?'BGS':n.length<8?'SGC':'PSA';
function fromCode(t){t=t.trim();if(/^https?:|\w\.\w+\//i.test(t)){const g=SITES.find(s=>s[0].test(t)),n=(t.match(/\d{6,13}/g)||[]).sort((a,b)=>b.length-a.length)[0];return g&&n?{grader:g[1],cert:n}:null}
  const n=t.replace(/[\s-]/g,'');return/^\d{7,13}$/.test(n)?{grader:guess(n),cert:n}:null}
function fromText(t){const g=/\bPSA\b/.test(t)?'PSA':/\bCGC\b|CERTIFIED GUARANTY/i.test(t)?'CGC':/BECKETT|\bBGS\b/i.test(t)?'BGS':/\bSGC\b/.test(t)?'SGC':'';
  return[...new Set((t.match(/(?<![\d/.])\d{7,13}(?![\d/.])/g)||[]))].map(n=>({grader:g&&!(g==='PSA'&&n.length>9)?g:guess(n),cert:n}))}
let zx,ocr;
const codes=async img=>{zx??=load('vendor/zxing.js').then(()=>ZXingWASM.prepareZXingModule({overrides:{locateFile:()=>'vendor/zxing_reader.wasm'},fireImmediately:true})).catch(e=>{zx=null;throw e});await zx;
  const r=await ZXingWASM.readBarcodes(img,{formats:['QRCode','MicroQRCode','DataMatrix','Code128','Code39','ITF','Codabar'],tryHarder:true,maxNumberOfSymbols:12});
  const m=new Map();for(const x of r)if(x.isValid){const c=fromCode(x.text);if(c)m.set(c.cert,m.get(c.cert)&&!/^http/i.test(x.text)?m.get(c.cert):c)}return[...m.values()]};
const words=async cv=>{ocr??=load('vendor/tesseract.min.js').then(()=>Tesseract.createWorker('eng',1,{workerBlobURL:false,workerPath:'vendor/worker.min.js',corePath:'vendor/tesseract-core-simd-lstm.wasm.js',langPath:'vendor'})).then(async w=>{await w.setParameters({tessedit_pageseg_mode:'11'});return w}).catch(e=>{ocr=null;throw e});
  return fromText((await(await ocr).recognize(cv)).data.text)};
/* Draw part of an image at a size the readers like. */
function draw(src,w,h,x=0,y=0,sw=w,sh=h,big=2000,grey=false){const k=Math.min(3,big/Math.max(sw,sh)),c=document.createElement('canvas');c.width=Math.round(sw*k);c.height=Math.round(sh*k);const g=c.getContext('2d',{willReadFrequently:true});if(grey)g.filter='grayscale(1) contrast(1.35)';g.drawImage(src,x,y,sw,sh,0,0,c.width,c.height);return c}
const pixels=c=>c.getContext('2d').getImageData(0,0,c.width,c.height);
async function photo(f){const b=await createImageBitmap(f,{imageOrientation:'from-image'});const got=await codes(pixels(draw(b,b.width,b.height,0,0,b.width,b.height,2400)));
  return got.length?{got}:{got:await words(draw(b,b.width,b.height,0,0,b.width,b.height,2400,true)),read:true}}
let stream,on=false,done;
const say=t=>$('sm').textContent=t;
const READ='Read from the printed number, so check every digit against the label.';
function stop(){on=false;if(stream)stream.getTracks().forEach(t=>t.stop());stream=null;$('vid').srcObject=null}
function finish(got,note){stop();$('sd').close();done(got,note)}
async function open(cb){done=cb;$('sd').showModal();$('cam').hidden=false;$('sr').hidden=false;say('Starting the camera.');
  try{stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment',width:{ideal:1920},height:{ideal:1080}}})}
  catch(e){$('cam').hidden=true;$('sr').hidden=true;return say(e&&e.name==='NotAllowedError'?'The camera is blocked for this page. Allow it in your browser, or choose a photo.':'No camera was found. Choose a photo instead.')}
  if(!$('sd').open)return stop();
  const v=$('vid');v.srcObject=stream;await v.play().catch(()=>{});on=true;say('Point at the QR code or barcode, front or back. No code? Fit the label in the box and tap Read printed number.');
  while(on){if(v.videoWidth){try{const got=await codes(pixels(draw(v,v.videoWidth,v.videoHeight,0,0,v.videoWidth,v.videoHeight,1600)));if(on&&got.length)return finish(got)}catch{if(on)say('The code reader did not load. Check your connection.');return}}await new Promise(r=>setTimeout(r,180))}}
$('sr').onclick=async()=>{const v=$('vid');if(!v.videoWidth)return;$('sr').disabled=true;say('Reading the number. Hold still for a moment.');
  try{const w=v.videoWidth,h=v.videoHeight,cv=draw(v,w,h,0,h*.2,w,h*.6,2400,true),got=await words(cv);if($('sd').open){if(got.length)finish(got,READ);else say('No number could be read. Move closer, avoid glare and try again.')}}catch{say('The number reader did not load. Check your connection.')}
  $('sr').disabled=false};
$('pick').onchange=async e=>{const files=[...e.target.files];e.target.value='';if(!files.length)return;on=false;const all=new Map();let bad=0,read=false;
  for(const[i,f]of files.entries()){say('Reading photo '+(i+1)+' of '+files.length+'.');try{const r=await photo(f);if(!r.got.length)bad++;read=read||r.read&&r.got.length>0;for(const c of r.got)all.set(c.cert,c)}catch{bad++}}
  if(all.size)finish([...all.values()],(read?READ:'Check this against the label, then add it.')+(bad?' '+bad+(bad===1?' photo':' photos')+' could not be read.':''));else{stop();$('cam').hidden=true;$('sr').hidden=true;say('No cert number was found. Try a closer photo of just the label, without glare.')}};
$('sx').onclick=()=>$('sd').close();$('sd').addEventListener('close',stop);
return{open,fromCode,fromText,photo}})();
