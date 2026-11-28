/* Layout-only behavior for the mobile Web client. */
(function(){
  const narrow=()=>matchMedia("(max-width:900px)").matches;
  function scrollPanel(el) {
    if(!narrow() || !el || !el.getClientRects().length) return;
    requestAnimationFrame(()=>el.scrollIntoView({block:"start",behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth"}));
  }
  document.addEventListener("DOMContentLoaded",()=>{
    const header=document.querySelector(".topbar,.camp-topbar");
    if(header){
      const update=()=>document.documentElement.style.setProperty("--web-header-height",Math.ceil(header.getBoundingClientRect().height)+"px");
      update(); window.addEventListener("resize",update);
      if("ResizeObserver" in window)new ResizeObserver(update).observe(header);
    }
    const side=document.getElementById("sideList");
    document.getElementById("webCloseSide")?.addEventListener("click",()=>side?.classList.remove("is-open"));
    document.getElementById("findingList")?.addEventListener("click",e=>{
      if(narrow() && e.target.closest("[data-id]")){
        side?.classList.remove("is-open"); scrollPanel(document.getElementById("detail"));
      }
    },true);
    document.getElementById("campList")?.addEventListener("click",e=>{
      if(e.target.closest("[data-i]"))scrollPanel(document.getElementById("campDetail"));
    },true);
    document.getElementById("thirdList")?.addEventListener("click",e=>{
      if(e.target.closest("[data-tf]"))scrollPanel(document.querySelector(".third-view"));
    },true);
  });
})();
