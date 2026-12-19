local context={authuser="root"}
local op,code,redirect,rendered,calls,fail
package.loaded["luci.dispatcher"]={context=context,build_url=function(...)return table.concat({...},"/")end}
package.loaded["luci.http"]={
    formvalue=function(key)assert(key=="op");return op end,
    status=function(value)code=value end,
    redirect=function(path)redirect=path end,
    header=function()end
}
package.loaded["luci.sys"]={
    call=function(cmd)
        local action=assert(cmd:match("^/etc/init%.d/dockerd (%w+) >/dev/null 2>&1$"))
        calls[#calls+1]=action
        if action==fail then return 1 end
        return 0
    end,
    exec=function(cmd)assert(cmd=="/etc/init.d/dockerd r76scheck 2>&1");return "fixture" end
}
package.loaded["luci.template"]={render=function(name,data)
    assert(name=="r76s_control/docker")
    rendered=data
end}
local f=assert(io.open("feeds/luci-app-r76s-status/files/controller/r76s_control.lua","r"))
local run=assert(loadstring(f:read("*a").."\nreturn docker_action"))()
f:close()
local function request(user,operation,blocked)
    context.authuser=user
    op,fail,calls,code,rendered,redirect=operation,blocked,{},nil,nil,nil
    run()
    return table.concat(calls,",")
end
assert(request("guest","start")=="" and code==403)
assert(request("root","start; id")=="" and code==400)
for _,operation in ipairs({"start","enable"}) do
    assert(request("root",operation,"r76scheck")=="r76scheck,enabled,running")
    assert(rendered.error_message and rendered.storage=="fixture" and not redirect)
    assert(request("root",operation)=="r76scheck,"..operation and redirect=="admin/services/r76s_docker")
end
for _,operation in ipairs({"stop","disable"}) do
    assert(request("root",operation,"r76scheck")==operation and redirect)
end
assert(request("root","enable","enable")=="r76scheck,enable,enabled,running" and rendered.error_message and not redirect)
print("Docker LuCI access, preflight refusal and independent stop/disable OK")
