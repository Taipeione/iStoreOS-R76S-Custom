-- Mock UCI, service results and procfs. Never read or operate a host disk.
local source=string.rep("1",36)
local boot=string.rep("2",36)
local state={pending="1",source_boot=source,phase="prepared",transaction="tx",
    target_version="R76S-V2.0.1",target_release="25.12.6",target_kernel="7.3.9",standard_preserve="1"}
local data={
    ["/etc/openwrt_release"]="DISTRIB_REVISION='R76S-V2.0.1'\nDISTRIB_RELEASE='25.12.6'\nDISTRIB_TARGET='rockchip/armv8'\n",
    ["/proc/sys/kernel/osrelease"]="7.3.9\n",
    ["/proc/sys/kernel/random/boot_id"]=source
}
local calls,commits,fail={},0,nil
local cursor={
    get=function(_,_,_,k) return state[k] end,
    set=function(_,_,_,k,v) state[k]=v; return true end,
    delete=function(_,_,_,k) state[k]=nil; return true end,
    commit=function() commits=commits+1; return true end
}
local modules={
    uci={cursor=function()return cursor end},
    ["nixio.fs"]={readfile=function(p)return data[p]end,writefile=function(p,v)data[p]=v;return true end},
    ["luci.sys"]={call=function(cmd)
        local step=assert(cmd:match("^/usr/libexec/r76s/(.-) >"))
        calls[#calls+1]=step
        return fail==step and 1 or 0
    end}
}
local function check(expected,commands)
    calls={}
    local env=setmetatable({require=function(m)return assert(modules[m]) end,
        os={exit=function(code)error("exit "..code,0)end},io={stderr={write=function()end}}},{__index=_G})
    local fn=assert(loadfile("feeds/r76s-core/files/usr/libexec/r76s/r76s-ota-result"))
    setfenv(fn,env)
    local ok,err=pcall(fn)
    if expected=="complete" then
        assert(ok,err)
        assert(state.pending=="0" and state.phase=="complete" and commits==1)
        assert(state.observed_boot==boot and state.observed_version==state.target_version)
        assert(state.observed_kernel=="7.3.9" and not state.standard_preserve)
    else
        assert(not ok and err=="exit 1",err)
        assert(state.pending=="1" and state.standard_preserve=="1" and commits==0)
    end
    assert(data["/tmp/r76s-ota-result"]==expected)
    assert(#calls==commands,table.concat(calls,","))
end
check("awaiting_reboot",0)
data["/proc/sys/kernel/random/boot_id"]=boot
state.transaction=nil; check("missing_record",0); state.transaction="tx"
state.target_version="R76S-V2.0.2"; check("wrong_version",0); state.target_version="R76S-V2.0.1"
state.target_kernel="different"; check("wrong_kernel",0); state.target_kernel="7.3.9"
fail="gpt.py postboot"; check("wrong_media",1)
fail="r76s-service-manager restore custom"; check("restore_failed",2)
fail="r76s-config-migrate"; check("migration_failed",3)
fail="r76s-healthcheck"; check("health_failed",4)
check("health_failed",2)
fail=nil; check("complete",2)
check("complete",0)
print("R76S postboot identity, retained snapshot, health retry and commit OK")
