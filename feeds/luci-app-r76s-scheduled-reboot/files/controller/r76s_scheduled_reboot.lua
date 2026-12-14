module("luci.controller.r76s_scheduled_reboot", package.seeall)

local dispatcher = require "luci.dispatcher"
local http = require "luci.http"
local sys = require "luci.sys"
local uci = require "luci.model.uci".cursor()

local function settings()
    local data = {
        enabled = uci:get("r76s_reboot", "main", "enabled") == "1",
        mode = uci:get("r76s_reboot", "main", "mode") or "daily",
        weekdays = uci:get("r76s_reboot", "main", "weekdays") or "1",
        hour = tonumber(uci:get("r76s_reboot", "main", "hour")) or 3,
        minute = tonumber(uci:get("r76s_reboot", "main", "minute")) or 0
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
    for offset = 0, 8 do
        local candidate = os.time({
            year = today.year, month = today.month, day = today.day + offset,
            hour = data.hour, min = data.minute, sec = 0
        })
        local weekday = os.date("*t", candidate).wday - 1
        if candidate > now and (data.mode == "daily" or data.weekday[weekday]) then
            return os.date("%Y-%m-%d %H:%M:%S %Z", candidate)
        end
    end
    return "无法计算"
end

local function render(message)
    local data = settings()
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
    entry({"admin", "system", "r76s_scheduled_reboot", "save"}, post("action_save")).leaf = true
    entry({"admin", "system", "r76s_scheduled_reboot", "reboot"}, post("action_reboot")).leaf = true
end

function action_index()
    render()
end

function action_save()
    local token = http.formvalue("token")
    if token ~= dispatcher.context.authtoken then return invalid("请求令牌无效，请刷新页面后重试") end
    local enabled = http.formvalue("enabled") == "1" and "1" or "0"
    local mode = http.formvalue("mode")
    local hour = integer(http.formvalue("hour"), 0, 23)
    local minute = integer(http.formvalue("minute"), 0, 59)
    local weekdays = posted_weekdays()
    if mode ~= "daily" and mode ~= "weekly" then return invalid("模式无效") end
    if not hour or not minute then return invalid("小时必须为 0-23，分钟必须为 0-59") end
    if mode == "weekly" and weekdays == "" then return invalid("每周模式至少选择一天") end
    uci:set("r76s_reboot", "main", "enabled", enabled)
    uci:set("r76s_reboot", "main", "mode", mode)
    uci:set("r76s_reboot", "main", "hour", tostring(hour))
    uci:set("r76s_reboot", "main", "minute", tostring(minute))
    uci:set("r76s_reboot", "main", "weekdays", weekdays ~= "" and weekdays or "1")
    uci:commit("r76s_reboot")
    local rc = sys.call("/usr/libexec/r76s/r76s-scheduled-reboot sync >/dev/null 2>&1")
    if rc ~= 0 then return invalid("计划已保存，但 cron 更新失败，请检查系统日志") end
    http.redirect(dispatcher.build_url("admin", "system", "r76s_scheduled_reboot"))
end

function action_reboot()
    local token = http.formvalue("token")
    if token ~= dispatcher.context.authtoken or http.formvalue("confirm") ~= "1" then
        return invalid("必须通过管理员页面确认重启")
    end
    sys.call("/usr/libexec/r76s/r76s-scheduled-reboot manual >/dev/null 2>&1")
    render("重启命令已提交，网络连接将中断。")
end
