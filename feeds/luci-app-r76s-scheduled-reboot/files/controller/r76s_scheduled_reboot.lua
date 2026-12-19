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
        date=uci:get("r76s_reboot",id,"date") or "",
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

local function exact_date(date,hour,minute)
    if type(date)~="string" then return nil end
    local y,m,d=date:match("^(%d%d%d%d)%-(%d%d)%-(%d%d)$")
    if not y or tonumber(y)<2026 or tonumber(y)>2099 then return nil end
    local stamp=os.time({year=tonumber(y),month=tonumber(m),day=tonumber(d),hour=hour,min=minute,sec=0})
    if stamp and os.date("%Y-%m-%d %H:%M", stamp)==date..string.format(" %02d:%02d",hour,minute) then return stamp end
end

local function next_run(data)
    if not data.enabled then return "未启用" end
    local now = os.time()
    if data.mode=="once" then
        local stamp=exact_date(data.date,data.hour,data.minute)
        if not stamp then return "日期无效" end
        return stamp>now and os.date("%Y-%m-%d %H:%M:%S %Z",stamp) or "已过期"
    end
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

local function countdown(fs)
    local dir="/var/run/r76s-reboot-pending/"
    if fs.access(dir.."cancel") then return 0 end
    local remaining=(tonumber(fs.readfile(dir.."deadline")) or 0)-os.time()
    return remaining>0 and remaining<=60 and remaining or 0
end

function action_pending()
    http.header("Cache-Control","no-store")
    http.prepare_content("application/json")
    http.write(string.format('{"seconds":%d}',countdown(require "nixio.fs")))
end

local function history(data,fs)
    local seconds=tonumber((fs.readfile("/proc/uptime") or ""):match("^(%d+)"))
    data.uptime=seconds and string.format("%d 天 %02d 小时 %02d 分",math.floor(seconds/86400),
        math.floor(seconds/3600)%24,math.floor(seconds/60)%60) or "未知"
    data.started=seconds and fs.access("/var/run/r76s-time-synced")
        and os.date("%Y-%m-%d %H:%M:%S %Z",os.time()-seconds) or "时间未同步"
    local boot=(fs.readfile("/proc/sys/kernel/random/boot_id") or ""):match("^([%x%-]+)")
    local labels={requested="已请求重启",failed="重启命令失败",observed="已观察到后续启动"}
    local entries={}
    data.reason="没有可关联的本功能重启请求"
    for line in (fs.readfile("/etc/r76s/reboot-history") or ""):gmatch("[^\r\n]+") do
        local stamp,event,slot,id=line:match("^(%d+) (%a+) (%w+) ([%x%-]+)$")
        if stamp and #stamp<=10 and labels[event] and (slot=="main" or slot=="manual" or slot:match("^plan[2-8]$")) then
            local source=slot=="manual" and "手动操作" or ("计划 "..(slot=="main" and "1" or slot:sub(-1)))
            if event=="observed" and id==boot then data.reason="上次请求来自"..source.."，实际复位原因未核实" end
            table.insert(entries,1,os.date("%Y-%m-%d %H:%M:%S",tonumber(stamp)).."  "..source.."  "..labels[event])
        end
    end
    data.history=#entries>0 and table.concat(entries,"\n") or "暂无重启记录"
end

local function render(message)
    local data = settings()
    local fs=require "nixio.fs"
    data.remaining=countdown(fs)
    history(data,fs)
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
    if type(value)~="string" or not value:match("^%d+$") or #value>2 then return nil end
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
    entry({"admin","system","r76s_scheduled_reboot","pending"},call("action_pending")).leaf=true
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
    if mode ~= "daily" and mode ~= "weekly" and mode ~= "monthly" and mode ~= "once" then return invalid("模式无效") end
    if not hour or not minute then return invalid("小时必须为 0-23，分钟必须为 0-59") end
    if mode == "weekly" and weekdays == "" then return invalid("每周模式至少选择一天") end
    local date=http.formvalue("date")
    if mode=="once" then
        local stamp=exact_date(date,hour,minute)
        if not stamp then return invalid("请选择有效的指定日期和时间") end
        if enabled=="1" and stamp<=os.time() then return invalid("指定日期和时间必须晚于当前时间") end
    end
    if not uci:get("r76s_reboot",id) then uci:section("r76s_reboot","scheduled_reboot",id,{}) end
    if mode=="once" then uci:set("r76s_reboot",id,"date",date) end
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
