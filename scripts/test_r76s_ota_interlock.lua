-- Run the backend with memory-only state and no shell access.
local function blocked(phase, busy)
    local calls, writes, unlocks, owns=0,0,0,false
    local fs={
        mkdirr=function() return true end,
        chmod=function() return true end,
        mkdir=function() owns=not busy; return owns end,
        rmdir=function() unlocks=unlocks+1; owns=false end,
        readfile=function(p)
            if p:match("state%.json$") then
                assert(owns,"state read without lock")
                return phase
            end
        end,
        writefile=function(p)
            if not p:find("/lock/",1,true) then writes=writes+1 end
            return true
        end,
        remove=function(p) assert(p:find("/lock/",1,true)); return true end,
        rename=function() writes=writes+1; return true end
    }
    local modules={
        ["nixio.fs"]=fs,
        ["nixio"]={getpid=function() return 42 end},
        ["luci.jsonc"]={parse=function(p) return {phase=p} end,stringify=function() return "failed" end},
        ["luci.sys"]={call=function() calls=calls+1; return 1 end}
    }
    local env=setmetatable({
        arg={"install"},
        require=function(name) return assert(modules[name]) end,
        os={date=os.date,exit=function(rc) error("exit "..rc,0) end},
        io={stderr={write=function() end}}
    },{__index=_G})
    local backend=assert(loadfile("feeds/r76s-core/files/usr/libexec/r76s/r76s-ota"))
    setfenv(backend,env)
    local ok,err=pcall(backend)
    assert(not ok and err=="exit 1")
    assert(calls==0 and writes==0 and unlocks==(busy and 0 or 1))
end
blocked("launching",false)
blocked("flashing",false)
blocked("prepared",true)
print("R76S OTA protected phases retained")
