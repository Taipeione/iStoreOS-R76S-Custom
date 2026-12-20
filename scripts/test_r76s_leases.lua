-- Synthetic UCI and lease state only. No dnsmasq or network operations.
local leases=dofile("feeds/luci-app-r76s-status/files/model/r76s/leases.lua")
local mac,ip,id="00:12:34:56:78:9A","192.168.100.101","r76s_00123456789a"
local other="00:12:34:56:78:9B"
local function context()
    return {now=500,leases="600 "..mac:lower().." "..ip.." box 01:08\n",
        lan={up=true,["ipv4-address"]={{address="192.168.100.1",mask=24}}},
        clients={{mac=mac,status="online",ipv4={ip}}}}
end
local db,dirty,failed,commits
local function reset()
    db={main={[".type"]="dnsmasq"},lan={[".type"]="dhcp",interface="lan"}}
    dirty,failed,commits=false,false,0
end
local function cursor()
    local buf={}
    for name,entry in pairs(db) do
        buf[name]={}
        for k,v in pairs(entry) do buf[name][k]=v end
    end
    return {
        load=function(_,pkg)return pkg=="dhcp" end,
        changes=function()return dirty and {dhcp={pending=true}} or {} end,
        get=function(_,pkg,name)assert(pkg=="dhcp");return buf[name] and buf[name][".type"] end,
        get_all=function(_,pkg,name)assert(pkg=="dhcp");return buf[name] end,
        foreach=function(_,pkg,kind,fn)
            assert(pkg=="dhcp")
            for _,entry in pairs(buf)do if entry[".type"]==kind then fn(entry) end end
        end,
        set=function(_,pkg,name,k,v)
            assert(pkg=="dhcp" and name==id)
            if v then buf[name][k]=v else buf[name]={[".name"]=name,[".type"]=k} end
            return true
        end,
        delete=function(_,pkg,name)assert(pkg=="dhcp" and name==id);buf[name]=nil;return true end,
        commit=function(_,pkg)
            assert(pkg=="dhcp")
            if failed then return false end
            db=buf;commits=commits+1;return true
        end
    }
end
local function run(op,ctx,reload,addr,key)
    return leases.apply(op,key or mac,addr or ip,ctx or context(),cursor,reload or function()return true end)
end
reset()
local ctx=context()
assert(#leases.describe(cursor(),ctx.clients,ctx.leases,ctx.now)==0 and ctx.clients[1].lease==ip)
assert(run("reserve")==200 and commits==1 and db[id].ip==ip)
local managed=leases.describe(cursor(),{},nil,nil)
assert(#managed==1 and managed[1].mac==mac and managed[1].ip==ip)
assert(run("reserve")==409 and run("release",nil,nil,"192.168.100.102")==409)
db[id].name="manual"
assert(run("release")==409 and db[id].name=="manual")
db[id].name=nil
assert(run("release",{})==200 and commits==2 and not db[id])
assert(run("release")==409 and run("replace")==400)
assert(run("reserve",nil,nil,"192.168.100.101;id")==400)
assert(run("reserve",nil,nil,"192.168.100.002")==400)
assert(run("reserve",nil,nil,nil,"FF:00:00:00:00:00")==400)
for _,mutate in ipairs({
    function(c)c.now=nil end,
    function(c)c.now=601 end,
    function(c)c.lan.up=false end,
    function(c)c.lan["ipv4-address"][1].mask=31 end,
    function(c)c.lan["ipv4-address"][1].address=ip end,
    function(c)c.lan["ipv4-address"][1].address="10.10.10.1" end,
    function(c)c.clients[1].status="offline" end,
    function(c)c.leases=c.leases.."0 "..other.." "..ip.." b *\n" end,
    function(c)c.clients[2]={mac=other,ipv4={ip}} end,
    function()db.lan.ignore="1" end,
    function()db.second={[".type"]="dnsmasq"} end,
    function()db.static={[".type"]="host",mac={other,mac:lower()},ip="192.168.100.8"} end,
    function()db.static={[".type"]="host",mac=other,ip=ip} end,
    function()db[id]={[".type"]="other"} end,
    function()dirty=true end
})do
    reset();ctx=context();mutate(ctx)
    assert(run("reserve",ctx)==409 and commits==0)
end
reset()
failed=true
assert(run("reserve")==500 and not db[id])
failed=false
local function retry()
    local n=0
    return function() n=n+1;return n==2 end
end
assert(run("reserve",nil,retry())==503 and commits==2 and not db[id])
assert(run("reserve")==200)
assert(run("release",{},retry())==503 and db[id].ip==ip)
assert(run("release",{},function()db[id]={[".type"]="changed"};return false end)==500)
assert(db[id][".type"]=="changed")
print("R76S DHCP reservations, conflicts, ownership and rollback OK")
