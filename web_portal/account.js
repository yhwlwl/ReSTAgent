const el=id=>document.getElementById(id);
const msg=(t)=>el("accountStatus").textContent=t;
let current;
function render(users){
  const box=el("users");box.replaceChildren();
  users.forEach(u=>{
    const row=document.createElement("div");row.className="member-row";
    const label=document.createElement("span");label.textContent=u.username+" · "+(u.role==="admin"?"管理员":"成员")+(u.active?"":" · 已禁用");
    const btn=document.createElement("button");btn.className="secondary";btn.textContent=u.active?"禁用":"启用";
    btn.disabled=u.id===current.id;
    btn.addEventListener("click",async()=>{try{const r=await RA.json("/api/web/users/"+u.id+"/active",{active:!u.active});render(r.users)}catch(e){msg(e.message)}});
    row.append(label,btn);box.append(row);
  });
}
(async()=>{
  try{
    current=(await RA.json("/api/web/me")).user;el("who").textContent=current.username+" · "+(current.role==="admin"?"管理员":"普通成员");
    if(current.role==="admin"){el("members").hidden=false;render((await RA.json("/api/web/users")).users)}
  }catch(e){msg(e.message)}
})();
el("passwordForm").addEventListener("submit",async e=>{
 e.preventDefault();try{await RA.json("/api/web/password",{old:el("old").value,new:el("new").value});RA.clear();location.replace("/login.html")}catch(x){msg(x.message)}
});
el("createForm").addEventListener("submit",async e=>{
 e.preventDefault();try{const r=await RA.json("/api/web/users",{username:el("newUser").value,password:el("newPass").value,role:el("role").value});render(r.users);e.target.reset();msg("账号已创建")}catch(x){msg(x.message)}
});
