// The reader. Everything here is an addition: with scripts off, the page is the whole book in order.
(()=>{
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const root=document.documentElement, main=$('main'), nav=$('#outline'), key='book/'+root.dataset.book+'/';
let storage=true;
const read=(k,d)=>{try{return JSON.parse(localStorage.getItem(key+k))??d}catch{return d}};
const save=(k,v)=>{try{localStorage.setItem(key+k,JSON.stringify(v))}catch{storage=false;$('#lost').hidden=false}};
const el=(tag,props={},...kids)=>{const e=Object.assign(document.createElement(tag),props);e.append(...kids);return e};
const title=c=>c.dataset.title;
// The chapter a passage is in. In a book of one chapter, the section.
const whereabouts=t=>{const c=t.closest('main>[id]');if(!c.matches('article'))return title(c);
  return $$('h2[id]',c).filter(h=>h===t||h.compareDocumentPosition(t)&4).map(h=>title(h)||h.textContent.trim()).pop()||title(c)};
// A passage that was cut leaves <span id="its-id" data-moved></span> in the passage that took over.
const find=id=>{const t=document.getElementById(id);return t?.hasAttribute('data-moved')?t.parentElement.closest('[id]'):t};
addEventListener('keydown',()=>root.classList.add('keys'),true);
addEventListener('pointerdown',()=>root.classList.remove('keys'),true);

// Where the reader is
const chapters=$$('main>[id]'), blocks=$$('main :is(p,h1,h2,h3,li,figure,summary)[id]');
const links=new Map($$('a',nav).map(a=>[decodeURIComponent(a.hash.slice(1)),a]));
const wide=matchMedia('(min-width:76rem)');
const barBottom=()=>$('.bar').getBoundingClientRect().bottom;
const chapterNow=()=>scrollY+innerHeight>=root.scrollHeight-2?chapters.at(-1):
  chapters.filter(c=>c.getBoundingClientRect().top<=barBottom()+innerHeight*.2).pop()||chapters[0];
const blockNow=()=>blocks.find(b=>b.offsetParent&&!b.closest('.lookup')&&b.getBoundingClientRect().bottom>barBottom()+8);
const goTo=(target,push=true)=>{
  for(let d=target.closest('details');d;d=d.parentElement.closest('details'))d.open=true;
  const lookup=lookups.get(target.closest('.lookup'));
  if(lookup){
    lookup.first.scrollIntoView({block:'center'});
    lookup.open(lookup.first,'activate');
    return;
  }
  if(push)history.pushState(null,'','#'+target.id);
  target.scrollIntoView();target.tabIndex=-1;target.focus({preventScroll:true});update();
};

// The line beside the list bends around the section titles. The bright part marks what is on screen.
const parts=$$('section',nav).map((part,i)=>{
  const list=$('ol',part), svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.classList.add('route');svg.setAttribute('aria-hidden','true');
  svg.innerHTML=`<clipPath id="lit${i}"><rect x="-4" width="40" height="0"/></clipPath><path/><path clip-path="url(#lit${i})"/>`;
  part.append(svg);part.style.position='relative';
  return {part,list,svg,rows:[]};
});
function draw(){
  for(const p of parts){
    const box=p.part.getBoundingClientRect();let d='',last;
    p.rows=$$('a',p.list).filter(a=>a.offsetParent).map(a=>{
      const r=a.getBoundingClientRect(),top=r.top-box.top,end=r.bottom-box.top,x=r.left-box.left+2;
      if(!last)d=`M${x} ${top+3}`;
      else if(Math.abs(x-last.x)>1){const y=(last.end+top)/2;d+=` V${y-7} L${x} ${y+7}`}
      last={x,end};return {a,top,end};
    });
    if(last)d+=` V${last.end-3}`;
    p.svg.setAttribute('width',40);p.svg.setAttribute('height',box.height);
    $$('path',p.svg).slice(-2).forEach(e=>e.setAttribute('d',d));
  }
  light();
}
let openPart,active;
function light(){
  const seen=$$('h2[id],h3[id]',active).filter(h=>links.has(h.id)&&!h.closest('details:not([open])')).map(h=>({id:h.id,top:h.getBoundingClientRect().top}));
  const at=seen.filter(h=>h.top<=barBottom()+innerHeight*.12).pop()?.id||active.id;
  const here=whereabouts(document.getElementById(at));
  if($('#here').textContent!==here){$('#here').textContent=here;$('#here').href='#'+(active.matches('article')?at:active.id)}
  const inView=new Set([at,...seen.filter(h=>h.top>barBottom()&&h.top<innerHeight-8).map(h=>h.id)]);
  for(const [id,a] of links){
    a.toggleAttribute('aria-current',id===at||id===active.id);if(a.hasAttribute('aria-current'))a.setAttribute('aria-current','location');
    a.classList.toggle('seen',inView.has(id));
  }
  for(const p of parts){
    const lit=p.rows.filter(r=>r.a.classList.contains('seen')), rect=$('rect',p.svg);
    rect.setAttribute('y',lit[0]?.top+3||0);rect.setAttribute('height',lit.length?lit.at(-1).end-lit[0].top-6:0);
  }
}
function update(){
  const now=chapterNow(), changed=now!==active;active=now;
  if(!nav.classList.contains('shown'))return light();
  const part=links.get(now.id)?.closest('section');
  // The list never moves under a pointer or a focused link.
  const busy=wide.matches&&nav.matches(':hover')||nav.contains(document.activeElement);
  if(part&&part!==openPart&&(!openPart||!busy)){
    openPart=part;for(const p of parts)p.part.classList.toggle('open',p.part===part);draw();
  }else light();
  const row=links.get(now.id);
  if(changed&&row&&!busy){const r=row.getBoundingClientRect(),n=nav.getBoundingClientRect();if(r.top<n.top+20||r.bottom>n.bottom-120)nav.scrollTop+=r.top-n.top-n.height/3}
}
nav.addEventListener('pointerleave',()=>update());
function showNav(on){nav.classList.toggle('shown',on);$('#contents').setAttribute('aria-expanded',on);if(on){active=undefined;update();draw()}}
$('#contents').onclick=()=>{const on=!nav.classList.contains('shown');if(wide.matches)save('list',on);showNav(on);if(on&&!wide.matches)links.get(active.id)?.focus()};
nav.addEventListener('click',e=>{const a=e.target.closest('a');if(!a||e.metaKey||e.ctrlKey)return;e.preventDefault();if(!wide.matches)showNav(false);goTo(document.getElementById(a.hash.slice(1)))});
addEventListener('keydown',e=>{if(e.key==='Escape'&&!wide.matches&&nav.classList.contains('shown')){showNav(false);$('#contents').focus()}});
wide.addEventListener('change',()=>showNav(wide.matches&&read('list',true)));
new ResizeObserver(()=>draw()).observe(nav);

// Looking something up leaves the page where it is
const peek=$('#peek');let back;
function place(sheet,near){
  const r=near.getBoundingClientRect();
  if(!sheet.matches(':popover-open'))sheet.showPopover();
  sheet.scrollTop=0;
  const h=sheet.offsetHeight,w=sheet.offsetWidth;
  sheet.style.left=Math.max(12,Math.min(innerWidth-w-12,r.left))+'px';
  sheet.style.top=(r.bottom+h+12<innerHeight?r.bottom+8:Math.max(8,r.top-h-8))+'px';
}
// Keep the original in reading order for print, fragment links, saved notes and scripts-off reading.
// Only enhance material that actually has a link. The browser manages light dismissal and Escape.
const lookups=new Map();
if('showPopover' in HTMLElement.prototype){
  const anchors=new Map();
  for(const a of $$('a[href^="#"]',main)){
    const id=a.getAttribute('href').slice(1);
    if(!anchors.has(id))anchors.set(id,[]);
    anchors.get(id).push(a);
  }
  for(const item of $$('p.source[id],figure[data-lookup][id]',main)){
    const refs=anchors.get(item.id);
    if(!refs)continue;
    const source=item.matches('p'), close=el('button',{type:'button',textContent:'Close'});
    const box=el('div',{className:'sheet lookup',popover:'auto',tabIndex:-1});
    box.setAttribute('role','region');
    box.setAttribute('aria-label',source?'Source':'Figure');
    item.before(box);box.append(item,el('div',{className:'row'},close));
    let opener,preview,leaving,returning;
    function open(a,mode){
      clearTimeout(leaving);
      opener=a;preview=mode==='hover';
      place(box,a);
      for(const ref of refs)ref.setAttribute('aria-expanded',String(ref===a));
      if(mode==='activate')box.focus({preventScroll:true});
    }
    function dismiss(){
      returning=true;box.hidePopover();
      opener.focus({preventScroll:true});returning=false;
    }
    close.onclick=dismiss;
    box.addEventListener('beforetoggle',e=>{
      if(e.newState==='closed')for(const ref of refs)ref.setAttribute('aria-expanded','false');
    });
    box.onkeydown=e=>{
      if(e.key==='Escape'){e.preventDefault();dismiss()}
    };
    box.onfocusout=e=>{
      if(!returning&&e.relatedTarget&&!box.contains(e.relatedTarget))box.hidePopover();
    };
    function leave(){
      clearTimeout(leaving);
      leaving=setTimeout(()=>{if(preview&&!box.matches(':hover,:focus-within'))box.hidePopover()},200);
    }
    box.onpointerenter=()=>clearTimeout(leaving);
    box.onpointerleave=leave;
    for(const a of refs){
      a.setAttribute('aria-controls',item.id);
      a.setAttribute('aria-expanded','false');
      if(!source)continue;
      a.onpointerenter=e=>{
        if(e.pointerType==='mouse'&&!$(':popover-open:not(.lookup)')&&!$('.lookup:focus-within')&&
           !a.matches(':focus'))open(a,'hover');
      };
      a.onpointerleave=leave;
      a.onfocus=()=>{if(!returning&&root.classList.contains('keys')&&!box.matches(':popover-open'))open(a,'focus')};
      a.onblur=e=>{if(opener===a&&!box.contains(e.relatedTarget))box.hidePopover()};
    }
    lookups.set(box,{open,first:refs[0]});
  }
  addEventListener('beforeprint',()=>{for(const box of lookups.keys())box.hidePopover()});
}
main.addEventListener('click',e=>{
  const a=e.target.closest('a[href^="#"]');if(!a||e.metaKey||e.ctrlKey||e.shiftKey)return;
  const target=find(a.getAttribute('href').slice(1));if(!target||!peek.showPopover)return;
  e.preventDefault();
  const lookup=lookups.get(target.closest('.lookup'));
  if(lookup)return lookup.open(a,'activate');
  if(a.closest('#resume')||target.matches('main>*'))return goTo(target);
  $('h2',peek).textContent=whereabouts(target);
  const copies=target.matches('h2,h3')?[target.nextElementSibling]:[target];
  $('.body',peek).replaceChildren(...copies.map(n=>{const c=n.cloneNode(true);[c,...$$('[id]',c)].forEach(x=>x.removeAttribute('id'));return c}));
  $('#read-there').onclick=()=>{const y=a.getBoundingClientRect().top;peek.hidePopover();goTo(target);back={a,y};$('#back').hidden=false};
  place(peek,a);$('#read-there').focus();
  peek.ontoggle=t=>{if(t.newState==='closed'&&document.activeElement===document.body)a.focus({preventScroll:true})};
});
$('#back').onclick=()=>{$('#back').hidden=true;const {a,y}=back;goTo(a.closest('[id]'));scrollBy(0,a.getBoundingClientRect().top-y);a.focus({preventScroll:true})};
$('#close-peek').onclick=()=>peek.hidePopover();

// Passages worth keeping
let notes=read('notes',[]);const keep=$('#keep');let picked;
document.addEventListener('selectionchange',()=>{
  const s=getSelection(), text=s.toString().trim();const at=s.anchorNode?.parentElement?.closest('main [id]');
  if(!text||!at||s.isCollapsed){keep.hidden=true;return}
  picked={id:at.id,quote:text.slice(0,1200)};
  const r=s.getRangeAt(0).getBoundingClientRect();keep.hidden=false;
  keep.style.left=Math.max(12,Math.min(innerWidth-keep.offsetWidth-12,r.left))+'px';keep.style.top=scrollY+r.bottom+10+'px';
});
keep.onpointerdown=e=>e.preventDefault();
keep.onclick=()=>{notes.push({...picked,note:''});save('notes',notes);getSelection().removeAllRanges();keep.hidden=true;listNotes();place($('#book-notes'),$('#notes'));$('#kept li:last-child textarea').focus()};
function listNotes(){
  $('#none').hidden=!!notes.length;$('#export').hidden=!notes.length;
  $('#kept').replaceChildren(...notes.map((n,i)=>{
    const t=el('textarea',{value:n.note,ariaLabel:'Your note'});t.oninput=()=>{n.note=t.value;save('notes',notes)};
    const x=find(n.id), go=x?el('a',{href:'#'+x.id,textContent:'Go there'}):'This passage has been cut.';
    if(x)go.onclick=e=>{e.preventDefault();$('#book-notes').hidePopover();goTo(x)};
    const del=el('button',{textContent:'Remove'});del.onclick=()=>{notes.splice(i,1);save('notes',notes);listNotes()};
    return el('li',{},el('q',{textContent:n.quote}),t,el('div',{className:'row'},go,del));
  }));
}
$('#notes').onclick=()=>{listNotes();place($('#book-notes'),$('#notes'))};
$('#export').onclick=()=>{
  const md='# '+document.title+'\n\n'+notes.map(n=>'> '+n.quote.replace(/\n/g,'\n> ')+'\n\n'+(n.note?n.note+'\n\n':'')).join('');
  const a=el('a',{href:URL.createObjectURL(new Blob([md],{type:'text/markdown'})),download:'notes.md'});a.click();URL.revokeObjectURL(a.href);
};

// A question in a figure. The first choice shows the outcome of every option.
for(const old of $$('.question .option')){
  const b=el('button',{type:'button'},...old.childNodes);
  for(const {name,value} of old.attributes)b.setAttribute(name,value);
  old.replaceWith(b);
}
for(const ask of $$('.question')){const said=el('p',{className:'said'});said.setAttribute('role','status');ask.append(said)}
document.addEventListener('click',e=>{
  const chosen=e.target.closest('button.option'), ask=chosen?.closest('.question');
  if(!ask||ask.classList.contains('answered'))return;
  ask.classList.add('answered');chosen.setAttribute('aria-pressed','true');
  $$('.option',ask).forEach(b=>b.setAttribute('aria-disabled','true'));
  const [yes,no,thisOne]=(ask.dataset.words||'Yes.|Not this one.|This one.').split('|');
  const right=$('[data-right]',ask), mine=chosen.closest('li'), sum=$('.sum',ask), verdict=mine===right?yes:no;
  const under=li=>$$('.why',li).find(w=>!w.closest('.option'));
  const say=(at,word)=>{if(at)($('p',at)||at).prepend(el('strong',{textContent:word+' '}));return at};
  if(right){
    say(under(mine),verdict)||say(sum,verdict);
    if(mine!==right)say(under(right),thisOne);
  }
  $('.said',ask).textContent=[...$$('.why',mine),...(right&&right!==mine?$$('.why',right):[]),sum].filter(Boolean).map(n=>n.textContent.trim()).join(' ');
});

// Type settings. The line being read stays put.
const settings=read('type',{});
function apply(k,v){
  const at=blockNow(),y=at?.getBoundingClientRect().top;
  if(v)root.dataset[k]=v;else delete root.dataset[k];
  $$(`#type [data-set=${k}]`).forEach(b=>b.setAttribute('aria-pressed',String(b.value===(v||''))));
  if(at&&scrollY)scrollBy(0,at.getBoundingClientRect().top-y);draw();
}
for(const k of ['size','leading','paper'])apply2(k);
function apply2(k){const v=settings[k]||'';if(v)root.dataset[k]=v;$$(`#type [data-set=${k}]`).forEach(b=>b.setAttribute('aria-pressed',String(b.value===v)))}
$('#type').onclick=e=>{const b=e.target.closest('[data-set]');if(b){settings[b.dataset.set]=b.value;save('type',settings);apply(b.dataset.set,b.value)}};
$('#aa').onclick=()=>place($('#type'),$('#aa'));

// Coming back
const linked=location.hash&&find(location.hash.slice(1));
if(linked&&lookups.has(linked.closest('.lookup'))){
  // The browser focuses the fragment after this script. Keep focus inside the open lookup.
  linked.tabIndex=-1;
  goTo(linked,false);
}
const last=read('place');const spot=last&&find(last);
if(spot&&!location.hash&&spot!==blocks[0]&&!spot.closest('details:not([open])')){
  chapters[0].prepend(el('p',{id:'resume'},el('a',{href:'#'+spot.id,textContent:'Continue in '+whereabouts(spot)})));
}
let timer,queued;
addEventListener('scroll',()=>{
  if(!queued)queued=requestAnimationFrame(()=>{queued=0;update()});
  clearTimeout(timer);timer=setTimeout(()=>{const b=blockNow();if(b&&scrollY>200)save('place',b.id)},400);
},{passive:true});
addEventListener('popstate',()=>{const t=find(location.hash.slice(1));if(t)goTo(t,false)});
showNav(wide.matches&&read('list',true));if(!active)update();
document.fonts?.ready.then(draw);
})();
