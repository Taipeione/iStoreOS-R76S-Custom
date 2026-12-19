-- LuCI rendering data only. No service or router calls.
for _,name in ipairs({"luci.dispatcher","luci.http","luci.sys"}) do package.loaded[name]={} end
package.loaded["luci.model.uci"]={cursor=function()return {} end}
local file=assert(io.open("feeds/luci-app-r76s-scheduled-reboot/files/controller/r76s_scheduled_reboot.lua","r"))
local text=file:read("*a")
file:close()
local exact,next_run,history,countdown=assert(loadstring(text.."\nreturn exact_date,next_run,history,countdown"))()
assert(exact("2028-02-29",8,9))
assert(not exact("2027-02-29",8,9))
assert(not exact("2028-00-17",8,9))
assert(not exact("2028-02-29; exit",8,9))
local now=os.time()
local future=os.date("%Y-%m-%d",now+86400*3)
local data={enabled=true,mode="once",date=future,hour=8,minute=9}
assert(next_run(data):find(future.." 08:09",1,true))
data.date=os.date("%Y-%m-%d",now-86400*3)
assert(next_run(data)=="已过期")
local files={
    ["/proc/uptime"]="92640.43 4410.6\n",
    ["/proc/sys/kernel/random/boot_id"]="def\n",
    ["/etc/r76s/reboot-history"]="1 requested plan4 abc\n2 observed plan4 def\n3 unknown main abc\n",
    ["/var/run/r76s-reboot-pending/deadline"]=tostring(now+48)
}
local fs={readfile=function(p)return files[p] end,access=function(p)return files[p]~=nil end}
history(data,fs)
assert(data.started=="时间未同步")
assert(data.uptime=="1 天 01 小时 44 分")
assert(data.reason:find("计划 4",1,true))
assert(not data.history:find("abc",1,true))
files["/proc/sys/kernel/random/boot_id"]="123\n"
files["/var/run/r76s-time-synced"]=""
history(data,fs)
assert(not data.reason:find("计划 4",1,true))
assert(data.started~="时间未同步")
assert(countdown(fs)>0 and countdown(fs)<=48)
files["/var/run/r76s-reboot-pending/cancel"]=""
assert(countdown(fs)==0)
print("R76S reboot dates, boot observation and countdown OK")
