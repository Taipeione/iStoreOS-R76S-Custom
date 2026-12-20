-- Read-only sample. No interface, path or command is accepted from the client.
local M = {}
function M.cpus(data)
    local result = {}
    for name,values in data:gmatch("(cpu%d+)%s+([%d ]+)") do
        local ticks,total = {},0
        for v in values:gmatch("%d+") do
            if #ticks==8 then break end -- guest time is already counted
            ticks[#ticks+1]=tonumber(v)
            total=total+tonumber(v)
        end
        if #ticks>=4 then
            result[#result+1]={id=name,total=total,idle=ticks[4]+(ticks[5] or 0)}
        end
    end
    return result
end

function M.snapshot()
    local fs = require "nixio.fs"
    local util = require "luci.util"
    local function read(p)
        return ((fs.readfile(p) or ""):gsub("%z",""):gsub("%s+$",""))
    end
    local function call(obj,method)
        local ok,r = pcall(util.ubus,obj,method,{})
        if ok and type(r)=="table" then return r end
        return {}
    end
    local function net(name)
        local n=call("network.interface."..name,"status")
        return {up=n.up,seconds=n.uptime,proto=n.proto,dev=n.l3_device,
            v4=n["ipv4-address"],v6=n["ipv6-address"],dns=n["dns-server"]}
    end
    local info=call("system","info")
    local b=call("system","board")
    local r={hostname=b.hostname,model=b.model,kernel=b.kernel,release=(b.release or {}).revision,
        soc=read("/proc/device-tree/compatible"):match("(rockchip,rk%d+)"),
        uptime=info.uptime,load=read("/proc/loadavg"):match("^([%d%. ]+)"),
        memory=info.memory,cores=M.cpus(read("/proc/stat")),ports={},thermal={},services={},
        wan=net("wan"),lan=net("lan"),wan6=net("wan_6")}
    if not r.wan6.up then r.wan6=net("wan6") end
    for _,c in ipairs(r.cores) do
        c.khz=tonumber(read("/sys/devices/system/cpu/"..c.id.."/cpufreq/scaling_cur_freq"))
    end
    local function paths(pattern)
        local iter=fs.glob(pattern)
        if type(iter)=="table" then
            local i=0
            return function() i=i+1; return iter[i] end
        end
        return iter or function() end
    end
    for path in paths("/sys/class/thermal/thermal_zone*") do
        local t=tonumber(read(path.."/temp"))
        if t then r.thermal[read(path.."/type")]=t/1000 end
    end
    for path in paths("/sys/class/net/*") do
        local name=path:match("/([^/]+)$")
        local physical=fs.access(path.."/device")
        if physical or name==r.wan.dev then
            r.ports[name]={physical=physical and true or false,carrier=read(path.."/carrier"),
                speed=tonumber(read(path.."/speed")),rx=tonumber(read(path.."/statistics/rx_bytes")),
                tx=tonumber(read(path.."/statistics/tx_bytes"))}
        end
    end
    local storage=require("luci.sys").exec("df -kP /overlay 2>/dev/null || df -kP / 2>/dev/null")
    local total,used=storage:match("\n%S+%s+(%d+)%s+(%d+)")
    if total then r.storage={total=tonumber(total)*1024,used=tonumber(used)*1024} end
    local services=call("service","list")
    for _,name in ipairs({"dnsmasq","odhcpd","smartdns","adguardhome","dockerd","passwall","passwall2","uhttpd"}) do
        local svc=services[name]
        if svc and type(svc.instances)=="table" then
            local running=false
            for _,instance in pairs(svc.instances) do
                if instance.running==true then running=true end
            end
            r.services[name]=running
        end
    end
    r.ota_ready=fs.access("/usr/share/r76s/ota-public.pem") and true or false
    if r.ota_ready then
        local m=require("luci.jsonc").parse(read("/tmp/r76s-ota/latest.json"))
        if type(m)=="table" and m.checked==true and m.current==r.release and m.newer==true then
            r.ota_update=m.revision
        end
    end
    r.at=tonumber(read("/proc/uptime"):match("^[%d%.]+"))
    local count=read("/var/run/r76s-client-count.json")
    if count~="" then
        local obj=require("luci.jsonc").parse(count)
        if type(obj)=="table" and type(obj.at)=="number" and r.at and r.at>=obj.at and r.at-obj.at<=45
            and type(obj.online)=="number" then r.online_clients=obj.online end
    end
    return r
end
return M
