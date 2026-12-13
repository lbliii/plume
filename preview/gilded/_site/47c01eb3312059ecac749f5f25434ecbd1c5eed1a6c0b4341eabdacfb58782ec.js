(()=>{
const allowed=new Set(["/docs/quickstart", "/product/publishing"]);
let timer,done=false;
const stop=()=>clearTimeout(timer);
function intent(event){
 const a=event.target.closest("a[href]");
 if(!a || !event.isTrusted || done)return;
 stop();
 timer=setTimeout(()=>{
  const net=navigator.connection;
  if(done || document.hidden || net?.saveData || /2g|3g/.test(net?.effectiveType||""))return;
  if(!a.isConnected || a.target || a.hasAttribute("download") || a.relList.contains("nofollow"))return;
  const u=new URL(a.href,location.href);
  if(u.origin!==location.origin || u.username || u.password || u.search || u.hash ||
     u.pathname===location.pathname || !allowed.has(u.pathname))return;
  const hint=document.createElement("link");
  hint.rel="prefetch";hint.as="document";hint.href=u.href;
  hint.referrerPolicy="no-referrer";done=true;
  document.head.append(hint);
 },180);
}
document.addEventListener("pointerover",intent);
document.addEventListener("focusin",intent);
for(const name of ["pointerout","focusout","pointerdown"])document.addEventListener(name,stop);
})();