/* Web-only transport. Original workbench UI and business logic load after this. */
(function(){
  const nativeFetch = window.fetch.bind(window);
  const BASE = window.RESTAGENT_API_BASE || "";
  const KEY = "restagent.web.session";
  const LOGIN = /^\/login(?:\.html)?\/?$/.test(location.pathname);
  const getToken = () => sessionStorage.getItem(KEY) || localStorage.getItem(KEY) || "";
  const clear = () => { sessionStorage.removeItem(KEY); localStorage.removeItem(KEY); };
  const toLogin = () => {
    clear();
    if (!LOGIN) location.replace("/login.html");
  };
  const save = (token,remember) => {
    clear(); (remember ? localStorage : sessionStorage).setItem(KEY,token);
  };
  function apiPath(input) {
    if(typeof input !== "string") return null;
    return input.startsWith("/api/") ? input : null;
  }
  async function transport(path,opts={}) {
    const headers=new Headers(opts.headers || {});
    headers.delete("X-Auth-Token"); // desktop token is not used by the Web boundary
    const token=getToken();
    if(token) headers.set("Authorization","Bearer "+token);
    const res=await nativeFetch(BASE+path,{...opts,headers,credentials:"omit",cache:"no-store"});
    if(res.status===401 && !LOGIN && !path.startsWith("/api/admin/")){
      toLogin();
    }
    return res;
  }
  window.fetch = (input,opts) => {
    const path=apiPath(input);
    return path ? transport(path,opts) : nativeFetch(input,opts);
  };
  async function json(path,body,method) {
    const res=await transport(path,{method:method || (body===undefined?"GET":"POST"),
       headers:body===undefined?{}:{"Content-Type":"application/json"},
       body:body===undefined?undefined:JSON.stringify(body)});
    let data={};try{data=await res.json()}catch(_){}
    if(!res.ok)throw new Error(data.error || "请求失败 ("+res.status+")");
    return data;
  }
  async function download(path) {
    const res=await transport(path);
    if(!res.ok) {
      let data={};try{data=await res.json()}catch(_){}
      throw new Error(data.error || "下载失败");
    }
    const disp=res.headers.get("Content-Disposition")||"";
    const m=disp.match(/filename\*=UTF-8''([^;]+)/i);
    const fallback=disp.match(/filename="?([^";]+)"?/i);
    let name="ReSTAgent-导出";
    if(m){try{name=decodeURIComponent(m[1])}catch(_){name=m[1]}}
    else if(fallback)name=fallback[1];
    const url=URL.createObjectURL(await res.blob());
    const a=document.createElement("a");a.href=url;a.download=name;
    document.body.append(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),60000);
  }
  const images=new Map();
  async function image(el,path) {
    if(!el)return;
    const tag=path;el.dataset.webImage=tag;
    let url=images.get(path);
    if(!url){
      const res=await transport(path);
      if(!res.ok)throw new Error("页面图读取失败");
      url=URL.createObjectURL(await res.blob());
      if(images.has(path))URL.revokeObjectURL(url);
      else images.set(path,url);
      url=images.get(path);
      while(images.size>12){const k=images.keys().next().value;URL.revokeObjectURL(images.get(k));images.delete(k)}
    }
    if(el.isConnected && el.dataset.webImage===tag)el.src=url;
  }
  function eventSource(path) {
    const c=new AbortController();
    const es={onmessage:null,onerror:null,close:()=>c.abort()};
    (async()=>{
      let lastId="",ended=false;
      while(!ended && !c.signal.aborted){
        try {
          const res=await transport(path,{signal:c.signal,headers:lastId?{"Last-Event-ID":lastId}:{}});
          if(!res.ok || !res.body)throw new Error("无法读取实时审查");
          const reader=res.body.getReader(),dec=new TextDecoder();
          let buffer="";
          for(;;){
            const {done,value}=await reader.read();if(done)break;
            buffer+=dec.decode(value,{stream:true});
            let i;
            while((i=buffer.indexOf("\n\n"))>=0){
              const part=buffer.slice(0,i);buffer=buffer.slice(i+2);
              const id=part.match(/^id:\s*(.+)$/m);if(id)lastId=id[1];
              const data=part.split("\n").filter(x=>x.startsWith("data:")).map(x=>x.slice(5).trim()).join("\n");
              if(data){
                try{if(JSON.parse(data).type==="done")ended=true}catch(_){}
                es.onmessage?.({data});
              }
            }
            if(ended || c.signal.aborted){await reader.cancel();break}
          }
        }catch(e){if(!c.signal.aborted)es.onerror?.(e)}
        if(!ended && !c.signal.aborted)await new Promise(r=>setTimeout(r,1500));
      }
    })();
    return es;
  }
  async function logout(){
    try{await json("/api/web/logout",{})}finally{toLogin()}
  }
  window.RA={json,save,clear,getToken,download,image,eventSource,logout,apiBase:BASE};
  if(!LOGIN && !getToken()) { document.documentElement.style.visibility="hidden";toLogin(); }
  document.addEventListener("click",e=>{
    const a=e.target.closest("a[href]");
    if(a && apiPath(a.getAttribute("href")||"")){
      e.preventDefault();download(a.getAttribute("href")).catch(err=>alert(err.message));
    }
  });
  document.addEventListener("DOMContentLoaded",async()=>{
    if(LOGIN)return;
    if(!getToken())return;
    try{
      const {user}=await json("/api/web/me");window.RA.user=user;
      const admin=document.getElementById("btnAdmin");
      if(admin && user.role!=="admin")admin.style.display="none";
      const label=document.querySelector("[data-web-user]");if(label)label.textContent=user.username;
    }catch(e){if(!getToken())return;console.warn("ReSTAgent session:",e.message)}
    document.querySelectorAll("[data-web-logout]").forEach(x=>x.addEventListener("click",logout));
  });
})();
