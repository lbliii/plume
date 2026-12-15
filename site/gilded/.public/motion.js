/* A reversible sunset with a fixed celestial center. Values run from 0 to 1. */
function valleyController(draw){
 let at=0,frame=0;
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');
 const ease=n=>n*n*(3-2*n);
 function paint(n){
   at=Math.min(1,Math.max(0,n));
   const amber=ease(Math.min(1,at*2)),night=ease(Math.max(0,at*2-1));
   const root=document.documentElement.style;
   root.setProperty('--amber',String(amber));
   root.setProperty('--night',String(night));
   root.setProperty('--flare',String(.75*Math.pow(Math.sin(Math.PI*at),4)));
   draw(at);
 }
 function jump(n){cancelAnimationFrame(frame);paint(n)}
 function go(to,ms=1850,done=()=>{}){
   cancelAnimationFrame(frame);
   const from=at,start=performance.now(),duration=ms*Math.abs(from-to);
   if(reduced.matches||duration<1){paint(to);done();return}
   function tick(now){
     const t=Math.min(1,Math.max(0,(now-start)/duration));
     paint(from+(to-from)*ease(t));
     if(t<1)frame=requestAnimationFrame(tick);else done();
   }
   frame=requestAnimationFrame(tick);
 }
 return {go,jump,at:()=>at};
}
