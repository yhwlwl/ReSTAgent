document.getElementById("loginForm").addEventListener("submit",async e=>{
  e.preventDefault();
  const b=document.getElementById("submit"),err=document.getElementById("error");
  err.textContent="";b.disabled=true;b.textContent="正在登录…";
  try{
    const remember=document.getElementById("remember").checked;
    const result=await RA.json("/api/web/login",{
      username:document.getElementById("username").value,password:document.getElementById("password").value,remember
    });
    RA.save(result.token,remember);location.replace("/");
  }catch(ex){err.textContent=ex.message;b.disabled=false;b.textContent="进入 ReSTAgent →";}
});
if(RA.getToken())RA.json("/api/web/me").then(()=>location.replace("/")).catch(()=>RA.clear());
