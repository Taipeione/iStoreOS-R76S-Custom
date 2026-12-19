-- Actual import and HTTP receiver with memory-only files, no network or devices.
local path="/tmp/r76s-upload.Ab12cD34"
local root="/tmp/r76s-ota/"
local live="/tmp/firmware.img"
local key="/usr/share/r76s/ota-public.pem"
local index=root.."latest.json"
local board="friendlyarm,nanopi-r76s"
local function release(v)
    local name=v.."-squashfs-sysupgrade.img.gz"
    return {schema_version=2,project_id="taipeione.r76s.openwrt.v2",channel="R76S-openwrt-v2-stable",
        version=v,target="rockchip/armv8",kernel="7.3.9",openwrt_version="25.12.6",package_manager="apk",
        supported_devices={board},filesystem="squashfs",layout="r76s-mbr-64-512",image=name,
        url="https://github.com/Taipeione/iStoreOS-R76S-Custom/releases/download/"..v.."/"..name,
        sha256=string.rep("a",64),size=128,published_at="2026-01-01T00:00:00Z",changelog="fix"}
end
local files,fail,m,called,unexpected
local function yes()return true end
local function remove(p)files[p]=nil;return true end
local fs={
    access=function(p)return files[p]~=nil end,
    mkdirr=yes,mkdir=yes,chmod=yes,rmdir=yes,remove=remove,unlink=remove,
    readfile=function(p)return files[p]end,
    writefile=function(p,d)files[p]=d;return true end,
    rename=function(a,b)files[b]=assert(files[a]);return remove(a)end,
    stat=function(p)if files[p] then return {size=type(files[p])=="table" and 500 or #files[p]} end end
}
local function rejected(c)unexpected=c;error(c)end
local sys={
    exec=function(c)
        if c:match("^df ") then return fail=="space" and "0" or "999999" end
        if c:match("^sha256sum ") and c:find(path.."/image",1,true) then
            return fail=="digest" and string.rep("b",64) or m.sha256
        end
        return rejected(c)
    end,
    call=function(c)
        if c:match("^openssl pkeyutl %-verify") then
            called.signature=true
            assert(c:find(root.."ota-b.json.sig",1,true))
            return fail=="signature" and 1 or 0
        end
        if c:find(path.."/image",1,true) then
            if c:match("^fwtool ") then
                files[root.."image.meta"]={version={revision=fail=="fwtool" and "bad" or m.version,
                    version=m.openwrt_version,target=m.target},supported_devices={board}}
                return 0
            elseif c:find("gpt.py ota ",1,true) then
                called.layout=true;return fail=="layout" and 1 or 0
            elseif c:match("^/sbin/sysupgrade %-T ") then
                called.test=true;return fail=="sysupgrade" and 1 or 0
            end
        end
        return rejected(c)
    end
}
local modules={
    ["nixio.fs"]=fs,nixio={getpid=function()return 123 end},["luci.sys"]=sys,
    ["luci.jsonc"]={parse=function(x)if type(x)=="table" then return x end end,stringify=function(x)return x end},
    uci={cursor=function()return {get=function(_,_,_,k)if k=="pending" and fail=="pending" then return "1" end end}end}
}
local function run(args,success)
    local message
    local env=setmetatable({arg=args,os={date=os.date,time=os.time,exit=function(n)error("exit "..n,0)end},
        io={stderr={write=function(_,text)message=text end}},require=function(k)return assert(modules[k])end},{__index=_G})
    local fn=assert(loadfile("feeds/r76s-core/files/usr/libexec/r76s/r76s-ota"))
    setfenv(fn,env)
    local ok,err=pcall(fn)
    assert(ok==success and (ok or err=="exit 1"),message or tostring(err))
    assert(not unexpected,unexpected)
    assert(not files[root.."lock/pid"])
end
for _,fault in ipairs({"path","pending","key","missing","large","signature","project","device","layout",
                        "version","space","size","digest","fwtool","sysupgrade","none"}) do
    fail=fault
    m=release(fail=="version" and "R76S-V2.0.0" or "R76S-V2.0.1")
    if fail=="project" then m.project_id="old" end
    if fail=="device" then m.supported_devices={"other"} end
    called={}
    local old={slot="a",sha256="old"}
    files={[key]="public",[index]=old,[live]="old-image",[root.."ota-a.json"]="old",
        ["/tmp/sysinfo/board_name"]=board,["/etc/openwrt_release"]="DISTRIB_REVISION='R76S-V2.0.0'",
        [path.."/ota.json"]=m,[path.."/ota.json.sig"]="signature",[path.."/image"]=string.rep("X",128)}
    if fail=="key" then files[key]=nil end
    if fail=="missing" then files[path.."/ota.json.sig"]=nil end
    if fail=="large" then files[path.."/ota.json.sig"]=string.rep("x",65537) end
    if fail=="size" then files[path.."/image"]="short" end
    run({"import",fail=="path" and path.."/.." or path},fail=="none")
    if fail=="none" then
        assert(called.signature and called.layout and called.test)
        assert(files[index].source=="local" and files[index].slot=="b" and files[index].newer)
        assert(files[live..".sha256sum"]==m.sha256.."\n" and #files[live]==128)
        assert(files[root.."state.json"].phase=="verified")
        run({"install",string.rep("b",64),m.version},false)
        assert(files[root.."state.json"].message:find("目标镜像已变化",1,true))
        run({"install",m.sha256,"R76S-V2.0.2"},false)
        assert(files[root.."state.json"].message:find("目标镜像已变化",1,true))
    else
        assert(files[index]==old and files[live]=="old-image" and files[root.."ota-a.json"]=="old")
    end
end

-- LuCI multipart replay can deliver any ordering and arbitrary original filenames.
local f=assert(io.open("feeds/luci-app-r76s-updater/files/controller/r76s_updater.lua","r"))
local code=f:read("*a"); f:close()
local http={}
modules["luci.http"]=http
modules["luci.dispatcher"]={context={authuser="root",authtoken="expected"}}
for k,v in pairs(modules)do package.loaded[k]=v end
local receive,authorized=assert(loadstring(code.."\nreturn receive_bundle,authorized"))()
local denied
http.status=function(n)denied=n end
http.formvalue=function()return "wrong" end
assert(not authorized() and denied==403)
http.formvalue=function()return "expected" end
assert(authorized())
local oldio=io
local fake={open=function(p,mode)
    assert(mode=="wb" and (p==path.."/ota.json" or p==path.."/ota.json.sig" or p==path.."/image"))
    files[p]=""
    return {write=function(_,s)files[p]=files[p]..s;return true end,close=yes}
end}
getfenv(receive).io=fake
for _,kind in ipairs({"duplicate","unknown","zero","incomplete","oversize","ok"}) do
    files={}
    local imports=0
    sys.exec=function(c)
        imports=imports+1
        assert(c:find("r76s-ota import "..path.." 2>&1",1,true))
        assert(files[path.."/image"]=="1234" and files[path.."/ota.json.sig"]=="sig")
        return "\n__R76S_RC__0\n"
    end
    http.setfilehandler=function(cb)
        local meta={name="firmware",file="../../outside"}
        cb(meta,kind=="zero" and "" or "12",false)
        cb(meta,kind=="zero" and "" or "34",kind~="incomplete")
        cb({name="signature"},"sig",true)
        cb({name="metadata"},"json",true)
        if kind=="duplicate" then cb(meta,"x",true) end
        if kind=="unknown" then cb({name="unknown"},"x",true) end
    end
    local ok=receive(path,kind=="oversize" and 3 or 4)
    assert(ok==(kind=="ok") and imports==(ok and 1 or 0) and not next(files),kind)
end
getfenv(receive).io=oldio
print("R76S signed offline import, multipart limits, stale confirmation and no flash OK")
