-- Exercise the authenticated home action with dummy fields, never host files.
local context={authuser="root"}
local files,reads,rendered,cache={},0,nil,nil
package.loaded["luci.dispatcher"]={context=context}
package.loaded["nixio.fs"]={readfile=function(path)
    assert(path=="/etc/shadow" or path=="/rom/etc/shadow")
    reads=reads+1
    return files[path]
end}
package.loaded["luci.http"]={header=function(name,value)
    assert(name=="Cache-Control")
    cache=value
end}
package.loaded["luci.template"]={render=function(name,vars)
    assert(name=="r76s_status/home")
    for key in pairs(vars) do assert(key=="setup") end
    rendered=vars.setup
end}
local f=assert(io.open("feeds/luci-app-r76s-status/files/controller/r76s_status.lua","r"))
local home=assert(loadstring(f:read("*a").."\nreturn action_home"))()
f:close()
local original="daemon:*:1::::::\nroot:$6$fixtureA:1::::::\n"
local function run(active,rom,want)
    files["/etc/shadow"]=active
    files["/rom/etc/shadow"]=rom
    reads,rendered,cache=0,nil,nil
    home()
    assert(rendered==want and cache=="private, no-store")
    assert(reads==(context.authuser=="root" and 2 or 0))
end
run(original,original,"initial")
run(original:gsub(":1:",":2:"),original,"initial")
run(original:gsub("fixtureA","fixtureB"),original,"changed")
run(original,nil,"unknown")
run(nil,original,"unknown")
run(original..original,original,"unknown")
for _,bad in ipairs({"","*","!","!locked","unrecognized"}) do
    run("root:"..bad..":1::::::\n",original,"unknown")
end
context.authuser="guest";run(original,original,"hidden")
context.authuser=nil;run(original,original,"hidden")
print("R76S first-login guidance, private rendering and preserved credentials OK")
