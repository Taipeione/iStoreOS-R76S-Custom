module("luci.controller.r76s_scheduled_reboot", package.seeall)

local dispatcher = require "luci.dispatcher"
local http = require "luci.http"
local sys = require "luci.sys"
local uci = require "luci.model.uci".cursor()

local function selected()
    local id=http.formvalue("slot") or "main"
    if type(id)=="string" and (id=="main" or id:match("^plan[2-8]$")) then return id end
end

local function settings()
    local id=selected() or "main"
    local data = {
        slot=id,
        monthday=tonumber(uci:get("r76s_reboot",id,"monthday")) or 1,
        enabled = uci:get("r76s_reboot", id, "enabled") == "1",
        mode = uci:get("r76s_reboot", id, "mode") or "daily",
        weekdays = uci:get("r76s_reboot", id, "weekdays") or "1",
        hour = tonumber(uci:get("r76s_reboot", id, "hour")) or 3,
        minute = tonumber(uci:get("r76s_reboot", id, "minute")) or 0
    }
    data.weekday = {}
    for day in data.weekdays:gmatch("%d") do data.weekday[tonumber(day)] = true end
    return data
end

local function system_clock()
    return os.date("%Y-%m-%d %H:%M:%S %Z")
end

local function next_run(data)
    if not data.enabled then return "未启用" end
    local now = os.time()
    local today = os.date("*t", now)
    for offset = 0, 62 do
        local candidate = os.time({
            year = today.year, month = today.month, day = today.day + offset,
            hour = data.hour, min = data.minute, sec = 0
        })
        local weekday = os.date("*t", candidate).wday - 1
        if candidate > now and (data.mode == "daily" or (data.mode=="weekly" and data.weekday[weekday]) or (data.mode=="monthly" and os.date("*t",candidate).day==data.monthday)) then
            return os.date("%Y-%m-%d %H:%M:%S %Z", candidate)
        end
    end
    return "无法计算"
end

local function render(message)
    local data = settings()
    local fs=require "nixio.fs"
    data.deadline=tonumber(fs.readfile("/var/run/r76s-reboot-pending/deadline")) or 0
    data.remaining=math.max(0,data.deadline-os.time())
    data.events=(fs.readfile("/var/run/r76s-reboot-events") or ""):sub(-1600)
    data.now = system_clock()
    data.timezone = os.date("%Z")
    data.next_run = next_run(data)
    data.message = message or ""
    luci.template.render("r76s_scheduled_reboot/index", {data = data})
end

local function invalid(message)
    http.status(400, "Invalid schedule")
    render(message)
end

local function integer(value, minimum, maximum)
    local number = tonumber(value)
    if not number or number % 1 ~= 0 or number < minimum or number > maximum then return nil end
    return number
end

local function posted_weekdays()
    local values = http.formvalue("weekday")
    if type(values) ~= "table" then values = {values} end
    local selected = {}
    for _, value in ipairs(values) do
        local day = integer(value, 0, 6)
        if day ~= nil then selected[day] = true end
    end
    local result = {}
    for day = 0, 6 do if selected[day] then result[#result + 1] = tostring(day) end end
    return table.concat(result, ",")
end

function index()
    local root = entry({"admin", "system", "r76s_scheduled_reboot"}, call("action_index"), _("定时重启"), 92)
    root.dependent = false
    entry({"admin","system","r76s_scheduled_reboot","cancel"},post("action_cancel")).leaf=true
    entry({"admin", "system", "r76s_scheduled_reboot", "save"}, post("action_save")).leaf = true
    entry({"admin", "system", "r76s_scheduled_reboot", "reboot"}, post("action_reboot")).leaf = true
end

function action_index()
    render()
end

function action_save()
    local token = http.formvalue("token")
    if not dispatcher.context.authtoken or token ~= dispatcher.context.authtoken then return invalid("请求令牌无效，请刷新页面后重试") end
    local id=selected()
    if not id then return invalid("计划编号无效") end
    if http.formvalue("delete")=="1" and id~="main" then
        uci:delete("r76s_reboot",id)
        if not uci:commit("r76s_reboot") or sys.call("/usr/libexec/r76s/r76s-scheduled-reboot sync")~=0 then return invalid("删除计划失败") end
        return http.redirect(dispatcher.build_url("admin","system","r76s_scheduled_reboot"))
    end
    local monthday=integer(http.formvalue("monthday") or "1",1,31)
    if not monthday then return invalid("日期必须为 1 至 31") end
    local enabled = http.formvalue("enabled") == "1" and "1" or "0"
    local mode = http.formvalue("mode")
    local hour = integer(http.formvalue("hour"), 0, 23)
    local minute = integer(http.formvalue("minute"), 0, 59)
    local weekdays = posted_weekdays()
    if mode ~= "daily" and mode ~= "weekly" and mode ~= "monthly" then return invalid("模式无效") end
    if not hour or not minute then return invalid("小时必须为 0-23，分钟必须为 0-59") end
    if mode == "weekly" and weekdays == "" then return invalid("每周模式至少选择一天") end
    if not uci:get("r76s_reboot",id) then uci:section("r76s_reboot","scheduled_reboot",id,{}) end
    uci:set("r76s_reboot",id,"monthday",tostring(monthday))
    uci:set("r76s_reboot",id,"enabled",enabled)
    uci:set("r76s_reboot", id, "mode", mode)
    uci:set("r76s_reboot", id, "hour", tostring(hour))
    uci:set("r76s_reboot", id, "minute", tostring(minute))
    uci:set("r76s_reboot", id, "weekdays", weekdays ~= "" and weekdays or "1")
    if not uci:commit("r76s_reboot") then return invalid("保存失败") end
    local rc = sys.call("/usr/libexec/r76s/r76s-scheduled-reboot sync >/dev/null 2>&1")
    if rc ~= 0 then return invalid("计划已保存，但 cron 更新失败，请检查系统日志") end
    http.redirect(dispatcher.build_url("admin", "system", "r76s_scheduled_reboot").."?slot="..id)
end

function action_reboot()
    local token = http.formvalue("token")
    if not dispatcher.context.authtoken or token ~= dispatcher.context.authtoken or http.formvalue("confirm") ~= "1" then
        return invalid("必须通过管理员页面确认重启")
    end
    if sys.call("/usr/libexec/r76s/r76s-scheduled-reboot manual >/dev/null 2>&1")~=0 then return invalid("设备忙，重启已阻止") end
    render("重启命令已提交，网络连接将中断。")
end

function action_cancel()
    if not dispatcher.context.authtoken or http.formvalue("token")~=dispatcher.context.authtoken then return invalid("令牌无效") end
    if sys.call("/usr/libexec/r76s/r76s-scheduled-reboot cancel")~=0 then return invalid("没有待执行的重启") end
    render("已请求取消本次重启")
end
