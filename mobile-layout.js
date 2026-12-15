(()=>{
 const tracked=new WeakSet(),scan=()=>document.querySelectorAll('.tablewrap,.detailtable').forEach(box=>{
  if(tracked.has(box))return;tracked.add(box);
  box.setAttribute('tabindex','0');box.setAttribute('role','region');box.setAttribute('aria-label','Tabella: scorri orizzontalmente per leggere tutte le colonne');
  const update=()=>box.classList.toggle('mobile-table-overflow',box.scrollWidth>box.clientWidth+2);
  const observer=new ResizeObserver(update);observer.observe(box);const table=box.querySelector('table');if(table)observer.observe(table);update();
 });
 scan();const observer=new MutationObserver(scan);observer.observe(document.body,{childList:true,subtree:true});
})();

// Transfer focus away from the touched summary link before scrolling. This
// prevents mobile browsers from restoring that link into view on layout updates.
(()=>{
 let pinned=null,frame=0;
 const release=()=>{pinned=null;};
 for(const name of ['wheel','touchmove'])window.addEventListener(name,release,{passive:true});
 window.addEventListener('keydown',e=>{if(['ArrowUp','ArrowDown','PageUp','PageDown','Home','End',' '].includes(e.key))release();});
 window.addEventListener('pointerdown',e=>{if(e.target===document.documentElement)release();});
 const stabilize=()=>{if(frame)return;frame=requestAnimationFrame(()=>{frame=0;if(!pinned||document.querySelector('dialog[open]'))return;const delta=pinned.node.getBoundingClientRect().top-pinned.top;if(Math.abs(delta)>1)window.scrollBy({top:delta,behavior:'instant'});});};
 new MutationObserver(stabilize).observe(document.querySelector('main'),{childList:true,subtree:true});
 const resize=new ResizeObserver(stabilize);document.querySelectorAll('main>section,main>div,header').forEach(e=>resize.observe(e));
 document.querySelectorAll('.dashboard-toc a,.toc-return').forEach(link=>{
  link.addEventListener('click',event=>{
   if(event.defaultPrevented||event.button>0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
   const id=link.getAttribute('href')?.slice(1),target=id&&document.getElementById(id);
   if(!target)return;
   event.preventDefault();
   if(!target.hasAttribute('tabindex'))target.setAttribute('tabindex','-1');
   target.focus({preventScroll:true});
   history.replaceState(history.state,'','#'+id);
   target.scrollIntoView({behavior:'instant',block:'start'});
   pinned={node:target,top:target.getBoundingClientRect().top};
  });
 });
})();
