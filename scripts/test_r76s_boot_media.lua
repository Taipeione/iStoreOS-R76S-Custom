-- Exercise the controller's actual mount parser against stubbed proc/sysfs.
local data={}
for _,mod in ipairs({"luci.http","luci.sys","nixio","luci.jsonc"}) do package.loaded[mod]={} end
package.loaded["nixio.fs"]={readfile=function(path) return data[path] end}
local file=assert(io.open("feeds/luci-app-r76s-updater/files/controller/r76s_updater.lua","r"))
local source=file:read("*a")
file:close()
local boot=assert(loadstring(source.."\nreturn boot_info"))()
local mount="90 12 179:2 / /rom ro,relatime - squashfs /dev/root ro\n"
data["/proc/self/mountinfo"]=mount
local function set_media(name,kind,part)
    data["/sys/dev/block/179:2/uevent"]="MAJOR=179\nMINOR=2\nDEVNAME="..name.."p"..part.."\nDEVTYPE=partition\n"
    data["/sys/class/block/"..name.."/device/type"]=kind.."\n"
end
assert(not boot().safe)
set_media("mmcblk0","MMC","2")
assert(boot().safe and boot().medium=="eMMC" and boot().rom=="/dev/mmcblk0p2")
set_media("mmcblk2","SD","2")
assert(not boot().safe and boot().medium=="TF")
set_media("mmcblk1","MMC","8")
assert(not boot().safe)
set_media("mmcblk1","MMC","2")
assert(boot().safe)
data["/proc/self/mountinfo"]=mount..mount
assert(not boot().safe)
data["/proc/self/mountinfo"]=mount:gsub("squashfs","ext4")
assert(not boot().safe)
print("R76S LuCI boot media parser OK")
