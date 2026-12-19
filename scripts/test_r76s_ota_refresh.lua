-- Use the real Lua transaction and controller. Network, storage and OpenSSL
-- are test doubles. A signature result here is not a cryptographic test.
local run="/tmp/r76s-ota/"
local index=run.."latest.json"
local key="/usr/share/r76s/ota-public.pem"
local time="/var/run/r76s-time-synced"
local board="friendlyarm,nanopi-r76s"
local files={
    ["/etc/openwrt_release"]="DISTRIB_REVISION='R76S-V2.0.9'\nDISTRIB_RELEASE='25.12.6'\n",
    ["/tmp/sysinfo/board_name"]=board.."\n",
    ["/proc/sys/kernel/osrelease"]="7.3.9\n",
    ["/var/run/ota/ota.latest"]="[25.12.6-R76S-V2.9.9](fake)\n",
    [time]="", [run.."state.json"]={phase="failed"}
}
local function yes() return true end
local fs={
    mkdirr=yes,chmod=yes,mkdir=yes,rmdir=yes,
    access=function(p) return files[p]~=nil end,
    readfile=function(p) return files[p] end,
    writefile=function(p,d) files[p]=d; return true end,
    rename=function(a,b) files[b]=assert(files[a]); files[a]=nil; return true end,
    remove=function(p) files[p]=nil; return true end
}
local remote,fail,downloads,enabled,pending=nil,nil,0,"1","0"
local function release(version)
    local image=version.."-squashfs-sysupgrade.img.gz"
    return {schema_version=2,version=version,project_id="taipeione.r76s.openwrt.v2",
        channel="R76S-openwrt-v2-stable",layout="r76s-mbr-64-512",filesystem="squashfs",
        package_manager="apk",kernel="7.3.9",openwrt_version="25.12.6",target="rockchip/armv8",
        supported_devices={board},image=image,size=12345678,sha256=string.rep("f",64),
        url="https://github.com/Taipeione/iStoreOS-R76S-Custom/releases/download/"..version.."/"..image,
        published_at="2026-12-01T00:00:00Z",changelog="<b>test</b>"}
end
local sys={call=function(cmd)
    if cmd:match("^curl ") then
        assert(cmd:find("R76S-openwrt-v2-stable/ota.json",1,true))
        assert(cmd:find("--max-filesize 65536",1,true))
        assert(not cmd:find("sysupgrade"))
        downloads=downloads+1
        local path=assert(cmd:match(" %-o '([^']+)'"))
        if fail=="network" and path:match("%.sig$") then return 22 end
        files[path]=path:match("%.sig$") and "signature" or remote
        return 0
    end
    assert(cmd:match("^openssl pkeyutl %-verify"))
    local path=assert(cmd:match(" %-in '([^']+)'"))
    assert(files[path]==remote and files[path..".sig"]=="signature")
    return fail=="signature" and 1 or 0
end}
local modules={["luci.http"]={},["luci.sys"]=sys,["nixio.fs"]=fs,nixio={getpid=function()return 61 end},
    ["luci.jsonc"]={parse=function(v)if type(v)=="table" then return v end end,stringify=function(v)return v end},
    uci={cursor=function()return {get=function(_,_,_,k)
        if k=="auto_check" then return enabled end
        if k=="pending" then return pending end
    end} end}}
for k,v in pairs(modules) do package.loaded[k]=v end
local f=assert(io.open("feeds/luci-app-r76s-updater/files/controller/r76s_updater.lua","r"))
local status=assert(loadstring(f:read("*a").."\nreturn build_status"))()
f:close()
local function attempt(success,count,manual)
    downloads=0
    local before=files[run.."state.json"]
    local msg
    local env=setmetatable({arg={manual and "check" or "auto-check"},
        os={time=os.time,date=os.date,exit=function(rc) error("exit "..rc,0) end},
        io={stderr={write=function(_,m)msg=m end}}},{__index=_G})
    local backend=assert(loadfile("feeds/r76s-core/files/usr/libexec/r76s/r76s-ota"))
    setfenv(backend,env)
    local ok,why=pcall(backend)
    assert(ok==success and (ok or why=="exit 1"),msg or tostring(why))
    assert(downloads==count,msg)
    assert(not files[run.."lock/pid"])
    if not manual then assert(files[run.."state.json"]==before) end
end
remote=release("R76S-V2.0.10")
attempt(false,0)
files[key]="public"
assert(not status().checked)
enabled="0"; attempt(false,0); enabled="1"
pending="1"; attempt(false,0); pending="0"
files[time]=nil; attempt(false,0); files[time]=""
files["/tmp/firmware.img.part"]="pending"; attempt(false,0); files["/tmp/firmware.img.part"]=nil
attempt(true,2)
local first=files[index]
local view=status()
assert(first.newer and view.update_available and not view.can_install)
assert(view.current.kernel=="7.3.9" and view.latest.changelog=="<b>test</b>")
local checked="/tmp/r76s-ota-verify.state"
files[checked]="sha256=pass\ntarget_sha=wrong\nactual_sha=wrong\n"
assert(status().verify.sha256=="not_checked")
files[checked]="sha256=fail\ntarget_sha="..first.sha256.."\nactual_sha=wrong\n"
assert(status().verify.sha256=="fail")
files[checked]=nil
local pair=run.."ota-"..first.slot..".json"
for _,cause in ipairs({"network","signature","channel","missing notes"}) do
    fail=cause
    remote=release("R76S-V2.1.0")
    if cause=="channel" then remote.channel="R76S-stable" end
    if cause=="missing notes" then remote.changelog=nil end
    attempt(false,2)
    assert(status().refresh_error)
    assert(files[index]==first and files[pair].version==first.revision and files[pair..".sig"]=="signature")
end
fail=nil
remote=release("R76S-V2.0.8")
attempt(true,2)
assert(not status().refresh_error)
assert(not status().update_available and not status().is_latest and not status().can_install)
remote=release("R76S-V2.0.9")
attempt(true,2,true)
assert(status().is_latest and not status().update_available)
assert(files[run.."state.json"].phase=="checked")
assert(files["/var/run/ota/ota.latest"]:find("fake"))
print("R76S OTA refresh isolation, atomic cache and numeric version comparison OK")
