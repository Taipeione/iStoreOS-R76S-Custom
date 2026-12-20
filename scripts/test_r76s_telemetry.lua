-- Isolated parser tests. No host or router is queried.
local telemetry=dofile("feeds/luci-app-r76s-status/files/model/r76s/telemetry.lua")
local data={
    ["/proc/stat"]="cpu  17 0 0 20 0 0 0 0 0 0\ncpu0  12 2 3 40 1 2 3 4 7 8\ncpu7 4 1 0 4\n",
    ["/proc/uptime"]="51.4 350.00",
    ["/proc/device-tree/compatible"]="friendlyarm,nanopi-r76s\0rockchip,rk3576\0",
    ["/sys/class/net/eth1/speed"]="2500\n",
    ["/sys/class/net/eth1/statistics/rx_bytes"]="123456",
    ["/sys/class/thermal/thermal_zone1/type"]="soc",
    ["/sys/class/thermal/thermal_zone1/temp"]="42500",
}
package.loaded["nixio.fs"]={
 readfile=function(p)return data[p] end,
 glob=function(p)
    local path=p:find("thermal") and "/sys/class/thermal/thermal_zone1" or "/sys/class/net/eth1"
    return function()local v=path;path=nil;return v end
 end,
 access=function(p)return p:match("/device$")~=nil end
}
package.loaded["luci.util"]={ubus=function(obj,method)
 if obj=="system" and method=="board" then return {kernel="test",hostname="host"} end
 if obj=="network.interface.wan" then return {l3_device="eth1",up=true,password="NEVER_RETURN"} end
 error("not available")
end}
package.loaded["luci.sys"]={exec=function()return "Filesystem 1024-blocks Used Available Use% Mounted on\n/dev/loop0 1000 500 500 50% /overlay\n" end}
local d=telemetry.snapshot()
assert(#d.cores==2 and d.cores[1].total==67 and d.cores[1].idle==41 and d.cores[2].id=="cpu7")
assert(d.wan.password==nil and d.wan.up and d.ports.eth1.physical)
assert(d.ports.eth1.speed==2500 and d.ports.eth1.rx==123456 and d.ports.eth1.tx==nil)
assert(d.storage.used==512000 and d.thermal.soc==42.5 and d.soc=="rockchip,rk3576")
assert(d.kernel=="test" and not d.ota_ready and d.at==51.4)
assert(#telemetry.cpus("")==0)
data["/var/run/r76s-client-count.json"]="sample"
local stats={at=10,online=3}
package.loaded["luci.jsonc"]={parse=function(v)assert(v=="sample");return stats end}
assert(telemetry.snapshot().online_clients==3)
for _,stamp in ipairs({6,52}) do
    stats.at=stamp
    assert(telemetry.snapshot().online_clients==nil)
end
print("R76S telemetry parser OK")
