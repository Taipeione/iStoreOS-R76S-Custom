module("luci.controller.r76s_clients", package.seeall)

function index()
    entry({"admin","r76s_clients"},call("page"),_("终端管理"),2).dependent=false
    entry({"admin","r76s_clients","data"},call("data")).leaf=true
    entry({"admin","r76s_clients","save"},post("save")).leaf=true
    entry({"admin","r76s_clients","lease"},post("lease")).leaf=true
end

local config="r76s_clients"
local function allowed()
    local http=require "luci.http"
    http.header("Cache-Control","private, no-store")
    if require("luci.dispatcher").context.authuser=="root" then return true end
    http.status(403,"Forbidden")
    return false
end

local function sample()
    local fs=require "nixio.fs"
    local raw=fs.readfile("/var/run/r76s-clients.json")
    local obj=raw and require("luci.jsonc").parse(raw)
    local now=tonumber((fs.readfile("/proc/uptime") or ""):match("^[%d%.]+"))
    if type(obj)=="table" and type(obj.at)=="number" and now and now>=obj.at and now-obj.at<=45
        and type(obj.clients)=="table" then return obj end
end

local function section(mac)
    return "dev_"..mac:gsub(":",""):lower()
end

function page()
    if not allowed() then return end
    require("luci.template").render("r76s_control/clients")
end

function data()
    if not allowed() then return end
    local http=require "luci.http"
    local obj=sample()
    if not obj then http.status(503,"No recent observations");return end
    local cursor=require("uci").cursor()
    cursor:load(config)
    for _,item in ipairs(obj.clients) do
        local profile=cursor:get_all(config,section(item.mac)) or {}
        item.alias=profile.alias or ""
        item.group=profile.group or ""
        item.icon=profile.icon or "device"
    end
    local fs=require "nixio.fs"
    if cursor:load("dhcp") then
        obj.reservations=require("luci.model.r76s.leases").describe(cursor,obj.clients,
            fs.readfile("/tmp/dhcp.leases"),fs.access("/var/run/r76s-time-synced") and os.time() or nil)
    end
    http.prepare_content("application/json")
    http.write_json(obj)
end

local function label(value)
    if type(value)=="string" and #value<=96 and not value:find("[%c<>]") then
        return value:match("^%s*(.-)%s*$")
    end
end

function save()
    if not allowed() then return end
    local http=require "luci.http"
    local mac=http.formvalue("mac")
    local alias=label(http.formvalue("alias"))
    local group=label(http.formvalue("group"))
    local icon=http.formvalue("icon")
    if type(mac)~="string" or not mac:match("^%x%x:%x%x:%x%x:%x%x:%x%x:%x%x$") or
        not alias or not group or not ({device=true,phone=true,computer=true,tv=true,iot=true,nas=true})[icon] then
        http.status(400,"Invalid label");return
    end
    local obj=sample()
    local found=false
    for _,item in ipairs(obj and obj.clients or {}) do
        if item.mac==mac then found=true;break end
    end
    if not found then http.status(409,"Refresh required");return end
    local cursor=require("uci").cursor()
    local id=section(mac)
    if not cursor:load(config) then http.status(500,"Configuration unavailable");return end
    local ok=true
    if alias=="" and group=="" and icon=="device" then
        if cursor:get(config,id) then ok=cursor:delete(config,id) end
    else
        ok=cursor:set(config,id,"client") and cursor:set(config,id,"icon",icon)
        for key,value in pairs({alias=alias,group=group}) do
            if value~="" then ok=ok and cursor:set(config,id,key,value)
            elseif cursor:get(config,id,key) then ok=ok and cursor:delete(config,id,key) end
        end
    end
    if not ok or not cursor:commit(config) then http.status(500,"Cannot save");return end
    http.prepare_content("application/json")
    http.write_json({saved=true})
end

function lease()
    if not allowed() then return end
    local http=require "luci.http"
    local op,mac,ip=http.formvalue("op"),http.formvalue("mac"),http.formvalue("ip")
    local lock=require("nixio").open("/var/run/r76s-dhcp.lock","a",384)
    if not lock or not lock:lock("tlock") then
        if lock then lock:close() end
        http.status(409,"Busy");return
    end
    local ok,code=pcall(function()
        local ctx={}
        if op=="reserve" then
            local obj=sample()
            if not obj then return 409 end
            local fs=require "nixio.fs"
            ctx.clients=obj.clients
            ctx.lan=require("luci.util").ubus("network.interface.lan","status")
            ctx.leases=fs.readfile("/tmp/dhcp.leases")
            ctx.now=fs.access("/var/run/r76s-time-synced") and os.time() or nil
        end
        local sys=require "luci.sys"
        local function reload()
            return sys.call("/etc/init.d/dnsmasq reload >/dev/null 2>&1")==0 and
                   sys.call("/etc/init.d/dnsmasq running >/dev/null 2>&1")==0
        end
        if sys.call("/etc/init.d/dnsmasq running >/dev/null 2>&1")~=0 then return 409 end
        return require("luci.model.r76s.leases").apply(op,mac,ip,ctx,require("uci").cursor,reload)
    end)
    lock:close()
    if not ok or code~=200 then http.status(ok and code or 500,"DHCP change failed");return end
    http.prepare_content("application/json")
    http.write_json({saved=true})
end
