'use strict';
const $ = id => document.getElementById(id);
const active = (el, value) => el.setAttribute('aria-pressed', String(value));
const find = slug => examples.find(row => row.id === slug);
const text = (parent,tag,copy) => {
  const item=document.createElement(tag);
  item.textContent=copy;
  parent.append(item);
  return item;
};
function theme(mode) {
  document.documentElement.dataset.theme = mode;
  active($('theme'), mode === 'dark');
  $('theme').title = mode === 'dark' ? 'Use light colors' : 'Use dark colors';
}
const scheme = matchMedia('(prefers-color-scheme: dark)');
function restoreTheme() {
  let mode;
  try {
    mode = localStorage.getItem('fura-theme');
    if (!mode) {
      mode = localStorage.getItem('plume.theme');
      if (mode === 'light' || mode === 'dark') localStorage.setItem('fura-theme', mode);
    }
  } catch {}
  if (mode === 'oled') mode = 'dark';
  theme(mode === 'dark' || mode === 'light' ? mode : scheme.matches ? 'dark' : 'light');
}
restoreTheme();
scheme.addEventListener('change', restoreTheme);
window.addEventListener('pageshow', event => { if (event.persisted) restoreTheme(); });
window.addEventListener('storage', event => {
  if (!event.key || event.key === 'fura-theme') restoreTheme();
});
$('theme').onclick = () => {
  const value = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  theme(value);
  try { localStorage.setItem('fura-theme', value); } catch {}
};
const gilded = find('gilded');
const target = find('fieldnotes');
if ($('study')) {
  const buttons = document.querySelectorAll('[data-edit]');
  const routes = Object.keys(target.files).sort();
  const marks = routes.map(route => {
    const link = text($('marks'), 'a', '');
    link.dataset.plumeTrack = 'route';
    text(link, 'strong', route === '/' ? 'Home' : 'Entry');
    text(link, 'span', '');
    return link;
  });
  function edit(i) {
    buttons.forEach((button,index)=>active(button,index===i));
    const result = target.edits[i];
    $('old').textContent='−  '+result.before;
    $('new').textContent='+  '+result.after;
    $('owner').textContent=result.owners.join(', ');
    $('count').textContent=result.views.length+' of '+routes.length;
    routes.forEach((route,index)=>{
      const changed = result.views.includes(route);
      const link = marks[index];
      link.href = result.pages[route];
      link.querySelector('span').textContent = changed ? 'Changed' : 'Unchanged';
      link.classList.toggle('changed', changed);
    });
    $('reason').textContent = i === 0
      ? 'Only the entry uses this heading.'
      : 'Both pages use the same link back home.';
  }
  edit(0);

  const study=$('study');
  buttons.forEach((b,i)=>b.onclick=()=>{
    edit(i);
    const clock=window.PlumeMotion?.getTimeline(study);
    if (clock?.replay) clock.replay();
    else if (clock) {
      // A cached homepage may still embed the previous release.
      if (PlumeMotion.canMove(study)) clock.seek(0);
      clock.play();
    }
  });
  if (window.PlumeMotion?.choreograph && marks.length) {
    // Bind once, after creating the two persistent preview links.
    study.dataset.plumeTimeline='plume-review';
    $('new').dataset.plumeTrack='diff';
    $('owner').dataset.plumeTrack='source';
    $('count').dataset.plumeTrack='count';
    const easing='cubic-bezier(.2,.72,.22,1)';
    PlumeMotion.choreograph('plume-review',{
      duration:720,
      tracks:[
        {target:'diff',end:.35,easing,frames:[{opacity:.3,transform:'translateX(-12px)'},{opacity:1,transform:'none'}]},
        {target:'source',at:.16,end:.5,easing,frames:[{opacity:.3},{opacity:1}]},
        {target:'route',at:.32,end:.64,stagger:.35/marks.length,easing,
          frames:[{transform:'scaleY(.22)'},{transform:'scaleY(1)'}]},
        {target:'count',at:.55,easing,frames:[{opacity:.3},{opacity:1}]}
      ],
      setup({clock}) { clock.seek(1); }
    });
  }
}
if ($('case-study')) {
  const host=$('case-study');
  if (!gilded) text(host,'p','This build includes the journal example. Supply the converted Gilded app to reproduce the full case study.');
  else {
    text(host,'p','Changing “Publish one guide.” to “Publish one page.” changed '+gilded.edits[0].views.join(', ')+'. Changing the menu label from “Site” to “Main navigation” changed all '+gilded.edits[1].views.length+' routes.');
    text(host,'a','Explore the Gilded source →').href='gallery.html#gilded/source';
  }
}
function path(row,url) {return 'preview/'+row.id+'/'+row.files[url];}
if ($('picks')) {
  for(const row of examples.slice(0,$('collection')?featured:2)) {
    const card=text($('picks'),'article','');
    const link=text(card,'a','');
    link.setAttribute('aria-label','Try '+row.title);
    link.href='gallery.html#'+row.id;
    const holder=text(link,'div','');
    holder.className='thumb';
    const frame=text(holder,'iframe','');
    frame.loading='lazy';
    const loadPreview = () => { frame.src=path(row,row.start); };
    // WebKit can eagerly initialize offscreen example apps during the
    // homepage edit timeline. Keep the reserved thumbnail, defer its app.
    if ($('study') && 'IntersectionObserver' in window) {
      const observer = new IntersectionObserver(entries => {
        if (!entries.some(entry=>entry.isIntersecting)) return;
        observer.disconnect();
        loadPreview();
      }, {rootMargin:'96px 0px'});
      observer.observe(holder);
    } else loadPreview();
    frame.title=row.title;
    frame.tabIndex=-1;
    holder.inert=true;
    new ResizeObserver(([entry])=>frame.style.transform='scale('+entry.contentRect.width/1100+')').observe(holder);
    text(link,'h3',row.goal);
    text(card,'div',row.title+' · '+row.mode).className='kicker card-mode';
    text(card,'p',row.desc);
    const actions=text(card,'div','');
    actions.className='card-actions';
    for (const [label, href] of [['Try it',link.href],['View source',link.href+'/source'],['Follow guide',row.guide]]) {
      const action=text(actions,'a',label);
      action.href=href;
      action.setAttribute('aria-label',label+' for '+row.title);
    }
  }
}
if ($('collection')) {
  function library() {
    const list=$('list');
    list.replaceChildren();
    for (const row of examples.filter(row=>!['fieldnotes','gilded'].includes(row.id))) {
      if (!(row.id+' '+row.title+' '+row.desc).toLowerCase().includes($('filter').value.toLowerCase())) continue;
      const a=text(list,'a',row.id+' ↗');
      a.href='#'+row.id;
      text(a,'span',row.mode);
    }
    if(!list.children.length) text(list,'p','No examples found.');
  }
  library();
  $('filter').oninput=library;
  let current, width=0, sourceScript;
  function resize() {
    const scale=width ? Math.min(1,$('stage').clientWidth/width) : 1;
    const height=width===390?844:width===768?980:820;
    $('stage').style.height=height*scale+'px';
    const frame=$('frame');
    frame.style.width=width?width+'px':'100%';
    frame.style.height=height+'px';
    frame.style.transform='translateX(-50%) scale('+scale+')';
  }
  new ResizeObserver(resize).observe($('stage'));
  const sizes=document.querySelectorAll('[data-width]');
  sizes.forEach(b=>b.onclick=()=>{
    width=Number(b.dataset.width);
    sizes.forEach(btn=>active(btn,b===btn));
    resize();
  });
  sizes[0].click();
  function select(url) {
    $('route').value=url;
    $('open').href=path(current,url);
  }
  addEventListener('message', event => {
    if (event.source !== $('frame').contentWindow || !current || event.data?.gallery !== current.id) return;
    if (Object.hasOwn(current.files, event.data.route)) select(event.data.route);
  });
  function load(url) {
    select(url);
    $('frame').src=path(current,url);
  }
  $('route').onchange=()=>load($('route').value);
  const tabs=document.querySelectorAll('[data-tab]');
  tabs.forEach(b=>b.onclick=()=>location.hash=current.id+'/'+b.dataset.tab+$('route').value);
  $('file').onchange=()=> $('code').textContent=sourceFiles[$('file').value];
  function initialize(row,url) {
    // A different app can have its own document-transition policy and event handlers.
    const previous=$('frame');
    const fresh=previous.cloneNode(false);
    fresh.removeAttribute('src');
    previous.replaceWith(fresh);
    current=row;
    $('name').textContent=row.title;
    $('caption').textContent=row.desc+' · '+row.mode;
    $('route').replaceChildren();
    for (const route of Object.keys(row.files).sort()) $('route').add(new Option(route,route));
    load(url);
    $('file').replaceChildren();
    $('code').textContent='';
    sourceScript?.remove();
    sourceScript=document.createElement('script');
    sourceScript.src=row.id+'.js';
    sourceScript.onload=()=>{
      if(current!==row) return;
      const names=Object.keys(sourceFiles);
      for(const name of names) $('file').add(new Option(name,name));
      $('file').value=names.includes('page.plume')?'page.plume':names[0];
      $('file').onchange();
    };
    document.head.append(sourceScript);
    const owners=$('owners'), delivery=$('delivery');
    owners.replaceChildren();
    delivery.replaceChildren();
    text(owners,'h2',row.links.Ownership?'Asset owners':row.links.Delivery?'Layout chains':'Page boundaries');
    text(owners,'p',row.links.Ownership?'Inferred on a copy with no declared owners. Ambiguous assets stay shared.':
      row.links.Delivery?'Each chain shows the layout files and leaf template used to render a route.':'The mapper found these boundaries in the standalone template. Line numbers refer to the source file.');
    for (const part of row.ownership) text(owners,'pre',part);
    row.edits.forEach((result,i)=>{
      text(owners,'h3',i?'Shared label':'Page copy');
      text(owners,'pre',result.owners.join(', ')+'\n'+result.views.join('   '));
    });
    text(delivery,'h2','Build footprint');
    const fmt=n=>n.toLocaleString('en-US')+' bytes';
    text(delivery,'pre','Original   '+fmt(row.size)+(row.links.Ownership?'\nOptimized  '+fmt(row.measured)+'\nSaved      '+fmt(row.size-row.measured):''));
    text(delivery,'p','Raw output across '+Object.keys(row.files).length+' URL(s), before gallery link relocation and adapters. This measures files on disk. Browser transfers depend on compression and caching.');
    for (const [label,href] of Object.entries(row.links)) {
      const link=text(label==='Delivery'?delivery:owners,'a','Open '+label.toLowerCase()+' report ↗');
      link.href=href;
      link.target='_blank';
      link.rel='noopener';
    }
  }
  function navigate() {
    const [id,view,...parts]=location.hash.slice(1).split('/');
    const row=find(id);
    $('collection').hidden=!!row;
    $('detail').hidden=!row;
    if(!row) {
      current=null;
      $('frame').removeAttribute('src');
      if (id==='library') $('library').scrollIntoView();
      return;
    }
    const url=parts.length?'/'+parts.join('/'):row.start;
    const route=Object.hasOwn(row.files,url)?url:row.start;
    if (current!==row) { initialize(row,route); window.scrollTo(0,0); }
    else if(parts.length && route!==$('route').value) load(route);
    const tab=Array.from(tabs).some(b=>b.dataset.tab===view)?view:'preview';
    for (const b of tabs) {
      active(b,tab===b.dataset.tab);
      $(b.dataset.tab).hidden=tab!==b.dataset.tab;
    }
    resize();
  }
  addEventListener('hashchange',navigate);
  navigate();
}
