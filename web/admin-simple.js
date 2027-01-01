'use strict';
const $=id=>document.getElementById(id), app=window.Telegram?.WebApp;
const auth=app?.initData;
let nonce=crypto.randomUUID();
function body(){return Object.fromEntries(['mode','link','title','category','sizes','colors','cost','sale'].map(k=>[k,$(k).value]));}
async function request(route,data){const res=await fetch('/api/admin'+route,{method:data?'POST':'GET',headers:{Authorization:'tma '+(auth||''),'Content-Type':'application/json'},...(data?{body:JSON.stringify(data)}:{})});const p=await res.json();if(!res.ok)throw Error(p.error||'Xato');return p;}
let previewKey='', quoteVersion=0;
function quoteKey(){const b=body();delete b.sale;return JSON.stringify(b);}
function invalidate(){quoteVersion++;previewKey='';$('sale').value='';$('result').textContent='';}
function sourceFields(){
  const free=$('mode').value==='free';
  $('link').required=!free;
  $('linklabel').textContent=free?'Mahsulot havolasi (ixtiyoriy)':'BuyChina mahsulot havolasi';
  $('link').placeholder=free?'https://... (bo‘lmasa bo‘sh qoldiring)':'https://buychina.uz/...';
  $('advanced').hidden=free;
  if(free){$('advanced').open=false;if($('cost').value.includes('+'))$('cost').value='';}
}
$('mode').addEventListener('change',()=>{sourceFields();invalidate();calculate();});
sourceFields();
async function calculate(){
  if(!$('title').value||!$('sizes').value||!$('colors').value||!$('cost').value||($('link').required&&!$('link').value))return false;
  const version=++quoteVersion,key=quoteKey();
  try{const q=await request('/quote',body());if(version!==quoteVersion||key!==quoteKey())return false;
    $('sale').value=q.sale;previewKey=key;$('result').textContent=`Zaxirali tannarx: ${q.high.toLocaleString()} so‘m · Foyda: ${q.profit.toLocaleString()} so‘m. ${q.assumptions||''} Xariddan oldin aniq narx tekshiriladi.`;return true;
  }catch(e){if(version===quoteVersion)$('result').textContent=e.message;return false;}
}
function fill(list,rows,format){list.replaceChildren();for(const r of rows){const el=document.createElement('div');el.className='item';el.textContent=format(r);list.append(el);}}
async function refresh(){const p=await request('');fill($('productlist'),p.products,r=>`#${r.id} · ${r.title}\n${r.price.toLocaleString()} so‘m · ${r.post}`);fill($('orderlist'),p.orders,r=>`#${r.id} · ${r.title}\n${r.size} / ${r.color} × ${r.quantity}\n${r.status} · ${r.payment}`);$('panel').hidden=false;$('status').textContent='Admin tasdiqlandi.';}
for(const id of ['title','sizes','colors','cost','category','link']){$(id).addEventListener('input',invalidate);$(id).addEventListener('change',()=>{calculate();});}
for(const nav of document.querySelectorAll('nav button'))nav.onclick=()=>{for(const id of ['add','products','orders'])$(id).hidden=id!==nav.dataset.tab;};
$('quote').onclick=calculate;
const photos=[];
let imageWork=Promise.resolve(), saving=false;
function photoStatus(message=''){$('photostatus').textContent=photos.length+'/10 ta rasm'+(message?' · '+message:'');}
function renderPhotos(message=''){
  $('photolist').replaceChildren();
  photos.forEach((photo,i)=>{
    const card=document.createElement('div');card.className='photoitem';
    const img=document.createElement('img');img.src=photo;img.alt=(i+1)+'-rasm';
    const actions=document.createElement('div');actions.className='photocontrols';
    const label=document.createElement('span');label.textContent=String(i+1);
    function control(text,title,cb,disabled=false){const b=document.createElement('button');b.type='button';b.textContent=text;b.setAttribute('aria-label',title);b.disabled=disabled||saving;b.onclick=cb;return b;}
    actions.append(label,control('‹','Oldinga surish',()=>{[photos[i-1],photos[i]]=[photos[i],photos[i-1]];renderPhotos();},i===0),control('›','Orqaga surish',()=>{[photos[i+1],photos[i]]=[photos[i],photos[i+1]];renderPhotos();},i===photos.length-1),control('×','Rasmni o‘chirish',()=>{photos.splice(i,1);renderPhotos();}));
    card.append(img,actions);$('photolist').append(card);
  });photoStatus(message);
}
async function asJpeg(file){
  if(file.size>15_000_000)throw Error('Asl rasm 15 MB dan katta.');
  const url=URL.createObjectURL(file);
  try{
    const img=new Image();img.src=url;await img.decode();
    if(!img.naturalWidth||!img.naturalHeight||img.naturalWidth*img.naturalHeight>40_000_000)throw Error('Rasm o‘lchami juda katta.');
    const ratio=Math.min(1,1600/Math.max(img.naturalWidth,img.naturalHeight));
    const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(img.naturalWidth*ratio));canvas.height=Math.max(1,Math.round(img.naturalHeight*ratio));
    const ctx=canvas.getContext('2d');if(!ctx)throw Error('Rasmni tayyorlab bo‘lmadi.');
    ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,0,0,canvas.width,canvas.height);
    for(const quality of [0.9,0.75,0.6,0.45]){const data=canvas.toDataURL('image/jpeg',quality);if(data.startsWith('data:image/jpeg;base64,')&&data.length<2_666_000)return data;}
    throw Error('Rasmni 2 MB gacha siqib bo‘lmadi.');
  }finally{URL.revokeObjectURL(url);}
}
function addPhotos(files){
  if(saving)return;
  const list=Array.from(files);
  imageWork=imageWork.then(async()=>{
    let issue='';
    for(const file of list){
      if(photos.length>=10){issue='10 ta rasm chegarasi.';break;}
      if(!file.type.startsWith('image/')&&!/\.(jpe?g|png|webp|gif|bmp|avif|heic|heif)$/i.test(file.name||'')){issue='Faqat rasm yuboring.';continue;}
      try{const encoded=await asJpeg(file);if(!photos.includes(encoded))photos.push(encoded);else issue='Bir xil rasm takrorlanmadi.';}
      catch(e){issue=e.message==='The source image cannot be decoded.'?'Rasm formati ochilmadi. JPG/PNG qilib yuboring.':e.message;}
    }renderPhotos(issue);
  }).catch(()=>photoStatus('Rasmni yuklab bo‘lmadi.'));
}
$('pickphotos').onclick=()=>$('images').click();
$('images').onchange=e=>{addPhotos(e.target.files);e.target.value='';};
$('pastephotos').onclick=async()=>{
  if(saving)return;
  try{if(!navigator.clipboard?.read)throw Error();const items=await navigator.clipboard.read();const files=[];for(const item of items){const type=item.types.find(t=>t.startsWith('image/'));if(type)files.push(await item.getType(type));}
    if(files.length)addPhotos(files);else photoStatus('Buferda rasm yo‘q. Rasmni nusxalab Ctrl+V bosing.');
  }catch{$('dropzone').focus();photoStatus('Rasmni nusxalab Ctrl+V bosing yoki rasm tanlang.');}
};
document.addEventListener('paste',e=>{
  if($('panel').hidden||$('add').hidden||saving)return;
  const files=Array.from(e.clipboardData?.items||[]).filter(i=>i.kind==='file'&&i.type.startsWith('image/')).map(i=>i.getAsFile()).filter(Boolean);
  if(!files.length)return;e.preventDefault();addPhotos(files);
});
const zone=$('dropzone');
zone.addEventListener('dragover',e=>{e.preventDefault();zone.classList.add('drag');});
zone.addEventListener('dragleave',()=>zone.classList.remove('drag'));
zone.addEventListener('drop',e=>{e.preventDefault();zone.classList.remove('drag');addPhotos(e.dataTransfer.files);});
$('form').onsubmit=async e=>{e.preventDefault();if(saving)return;if(previewKey!==quoteKey()){await calculate();return;}saving=true;$('save').disabled=true;try{
  await imageWork;renderPhotos();if(!photos.length)throw Error('1–10 ta rasm yuklang.');if(photos.length<$('colors').value.split(',').filter(x=>x.trim()).length)throw Error('Har bir rang uchun mos rasm yuklang.');
  const images=photos.map(data=>data.split(',')[1]);const p=await request('/create',{...body(),images,nonce});
  $('result').textContent='Saqlandi: #'+p.id+' · '+p.message;$('form').reset();sourceFields();previewKey='';quoteVersion++;photos.length=0;nonce=crypto.randomUUID();await refresh();
}catch(e){$('result').textContent=e.message;}finally{saving=false;$('save').disabled=false;renderPhotos();}};
app?.ready();refresh().catch(e=>$('status').textContent='Bu panelni Telegram botdagi admin tugmasidan oching. '+e.message);
