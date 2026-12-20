local context={authuser="root"}
local mac="00:12:34:56:78:9A"
local obj={at=50,clients={{mac=mac}}}
local values={alias=" 客厅 ",icon="tv",group="家人",mac=mac}
local code,response,commits,profile,fail=nil,nil,0,{},false
package.loaded["luci.dispatcher"]={context=context}
package.loaded["luci.http"]={
    formvalue=function(k)return values[k] end,
    status=function(n)code=n end,
    header=function(k,v)assert(k=="Cache-Control" and v:find("no%-store"))end,
    prepare_content=function(t)assert(t=="application/json")end,
    write_json=function(v)response=v end
}
package.loaded["nixio.fs"]={readfile=function(p)
    if p=="/proc/uptime" then return "90.1 81.5" end
    assert(p=="/var/run/r76s-clients.json")
    return "sample"
end}
package.loaded["luci.jsonc"]={parse=function(raw)assert(raw=="sample");return obj end}
local function check(config,id)
    assert(config=="r76s_clients" and id=="dev_00123456789a")
end
package.loaded["uci"]={cursor=function()return {
    load=function(_,config)return config=="r76s_clients" end,
    get_all=function(_,c,id)check(c,id);return profile end,
    get=function(_,c,id,k)check(c,id);return profile[k or ".type"]end,
    set=function(_,c,id,k,v)check(c,id);profile[v and k or ".type"]=v or k;return true end,
    delete=function(_,c,id,k)check(c,id);if k then profile[k]=nil else profile={} end;return true end,
    commit=function(_,config)assert(config=="r76s_clients");commits=commits+1;return not fail end
}end}
local f=assert(io.open("feeds/luci-app-r76s-status/files/controller/r76s_clients.lua","r"))
local src=f:read("*a")
f:close()
assert(src:find('post("save")',1,true))
assert(src:find('post("lease")',1,true))
local save,data,page,lease=assert(loadstring(src.."\nreturn save,data,page,lease"))()
local function request(fn,user)
    code,response,context.authuser=200,nil,user or "root"
    fn()
    return code
end
for _,fn in ipairs({save,data,page,lease}) do assert(request(fn,"guest")==403) end
obj.at=44
assert(request(save)==409 and request(data)==503)
obj.at=91
assert(request(save)==409 and request(data)==503)
obj.at=50
for _,pair in ipairs({{"mac","AA:00:00:00:00:00",409},{"mac",";bad",400},{"icon","svg",400},
    {"group","a\nb",400},{"alias","<img>",400},{"alias",string.rep("a",97),400}})do
    local old=values[pair[1]]
    values[pair[1]]=pair[2]
    assert(request(save)==pair[3])
    values[pair[1]]=old
end
assert(commits==0)
assert(request(save)==200 and response.saved and commits==1)
assert(request(data)==200 and response.clients[1].alias=="客厅" and response.clients[1].group=="家人")
values.alias=""
assert(request(save)==200 and not profile.alias and profile.icon=="tv")
values.icon,values.group="device",""
assert(request(save)==200 and not next(profile))
fail=true
assert(request(save)==500 and not response)
local unlocked=0
local grant=false
package.loaded["nixio"]={open=function(path,mode)
    assert(path=="/var/run/r76s-dhcp.lock" and mode=="a")
    return {lock=function(_,kind)assert(kind=="tlock");return grant end,
            close=function()unlocked=unlocked+1 end}
end}
values.op="reserve"
assert(request(lease)==409 and unlocked==1)
grant=true
obj.at=1
assert(request(lease)==409 and unlocked==2)
values.op="release"
package.loaded["luci.sys"]={call=function(cmd)
    assert(cmd=="/etc/init.d/dnsmasq running >/dev/null 2>&1")
    return 1
end}
assert(request(lease)==409 and unlocked==3)
print("R76S LAN permissions, sample expiry, lease lock and UCI label writes OK")
