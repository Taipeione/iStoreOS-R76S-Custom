-- Reserve an existing DHCPv4 lease without editing unrelated host entries.
local M = {}
local function valid_mac(value)
    return type(value)=="string" and value:match("^%x%x:%x%x:%x%x:%x%x:%x%x:%x%x$")
        and value:upper()==value and value~="00:00:00:00:00:00" and tonumber(value:sub(1,2),16)%2==0
end

local function ipv4(value)
    if type(value)~="string" or not value:match("^%d+%.%d+%.%d+%.%d+$") then return end
    local result=0
    for token in value:gmatch("%d+") do
        local n=tonumber(token)
        if n>255 or tostring(n)~=token then return end
        result=result*256+n
    end
    return result
end

local function in_lan(ip, lan)
    local num=ipv4(ip)
    if not num or not lan or not lan.up then return false end
    local valid=false
    for _,addr in ipairs(lan["ipv4-address"] or {}) do
        local router,bits=ipv4(addr.address),tonumber(addr.mask)
        if router==num then return false end
        if router and bits and bits>=1 and bits<=30 and bits%1==0 then
            local size=2^(32-bits)
            local network=router-router%size
            if network<num and num<network+size-1 then valid=true end
        end
    end
    return valid
end

local function id(mac)
    return "r76s_"..mac:gsub(":",""):lower()
end

local function owned(host)
    if host[".type"]~="host" or not valid_mac(host.mac) or host[".name"]~=id(host.mac)
        or host.r76s_managed~="1" or not ipv4(host.ip) then return false end
    for key in pairs(host) do
        if key:sub(1,1)~="." and key~="mac" and key~="ip" and key~="r76s_managed" then return false end
    end
    return true
end

local function leases(text)
    local list={}
    for line in (text or ""):gmatch("[^\n]+") do
        local expires,mac,ip=line:match("^(%d+)%s+(%S+)%s+(%S+)")
        if expires and valid_mac(mac:upper()) and ipv4(ip) then
            list[#list+1]={mac=mac:upper(),ip=ip,expires=tonumber(expires)}
        end
    end
    return list
end

function M.describe(cursor, clients, text, now)
    local managed, active={},{}
    cursor:foreach("dhcp","host",function(host)
        if owned(host) then managed[#managed+1]={mac=host.mac,ip=host.ip} end
    end)
    for _,v in ipairs(leases(text)) do
        if v.expires==0 or (now and v.expires>now) then active[v.mac]=v.ip end
    end
    for _,item in ipairs(clients) do
        for _,ip in ipairs(item.ipv4 or {}) do
            if item.status=="online" and ip==active[item.mac] then item.lease=ip end
        end
    end
    return managed
end

local function matches(host, mac)
    local list=type(host.mac)=="table" and host.mac or {host.mac}
    for _,entry in ipairs(list) do
        for address in entry:upper():gmatch("[^,%s]+") do
            if address:gsub("-",":")==mac or address:find("*",1,true) then return true end
        end
    end
    return false
end

local function available(c,mac,ip,ctx)
    if not in_lan(ip,ctx.lan) then return false end
    local seen,active=false,false
    for _,item in ipairs(ctx.clients or {}) do
        for _,value in ipairs(item.ipv4 or {}) do
            if value==ip then
                if item.mac~=mac then return false end
                seen=item.status=="online"
            end
        end
    end
    for _,v in ipairs(leases(ctx.leases)) do
        if v.ip==ip and v.mac~=mac then return false end
        if v.ip==ip and v.mac==mac and (v.expires==0 or (ctx.now and v.expires>ctx.now)) then active=true end
    end
    if not seen or not active or c:get("dhcp",id(mac)) then return false end
    local collision,servers,pool=false,0,false
    c:foreach("dhcp","dnsmasq",function(s)
        servers=servers+1
        if (s.leasefile or "/tmp/dhcp.leases")~="/tmp/dhcp.leases" then collision=true end
    end)
    c:foreach("dhcp","dhcp",function(s)
        if s.interface=="lan" and (s.ignore or "0")=="0" and (s.dhcpv4 or "server")=="server" then pool=true end
    end)
    c:foreach("dhcp","host",function(host)
        if matches(host,mac) or host.ip==ip then collision=true end
    end)
    return servers==1 and pool and not collision
end

local function write(c,mac,ip,add)
    local name=id(mac)
    if add then
        return c:set("dhcp",name,"host") and c:set("dhcp",name,"mac",mac)
            and c:set("dhcp",name,"ip",ip) and c:set("dhcp",name,"r76s_managed","1")
    end
    return c:delete("dhcp",name)
end

local function clean(c)
    return c:load("dhcp") and not next(c:changes("dhcp"))
end

function M.apply(op,mac,ip,ctx,cursor,reload)
    if (op~="reserve" and op~="release") or not valid_mac(mac) or not ipv4(ip) then return 400 end
    local c=cursor()
    if not clean(c) then return 409 end
    local add=op=="reserve"
    if add then
        if not available(c,mac,ip,ctx) then return 409 end
    else
        local host=c:get_all("dhcp",id(mac)) or {}
        if not owned(host) or host.ip~=ip then return 409 end
    end
    if not write(c,mac,ip,add) or not c:commit("dhcp") then return 500 end
    if reload() then return 200 end
    -- Roll back only our own unchanged section. Preserve concurrent edits.
    local undo=cursor()
    if not clean(undo) then return 500 end
    local host=undo:get_all("dhcp",id(mac))
    if add then
        if not host or not owned(host) or host.ip~=ip then return 500 end
    elseif host then
        return 500
    else
        local conflict=false
        undo:foreach("dhcp","host",function(h)
            if matches(h,mac) or h.ip==ip then conflict=true end
        end)
        if conflict then return 500 end
    end
    if write(undo,mac,ip,not add) and undo:commit("dhcp") and reload() then return 503 end
    return 500
end

return M
