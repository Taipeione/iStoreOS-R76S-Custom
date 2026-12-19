module('luci.controller.r76s_control',package.seeall)
function index()
    local e=entry({'admin','services','r76s_control'},call('page'),_('R76S 服务与 DNS'),59)
    e.dependent=false
    entry({'admin','services','r76s_docker'},call('docker_page'),_('Docker 存储与启动'),58).dependent=false
    entry({'admin','services','r76s_docker','action'},post('docker_action')).leaf=true
    entry({'admin','services','r76s_control','apply'},post('apply')).leaf=true
end
function page()
    local uci=require('luci.model.uci').cursor()
    require('luci.template').render('r76s_control/index',{mode=uci:get('r76s','main','dns_mode') or 'system'})
end
function apply()
    local http=require 'luci.http'
    local sys=require 'luci.sys'
    local kind=http.formvalue('kind')
    local value=http.formvalue('value')
    local command
    if kind=='dns' and ({system=true,smartdns=true,adguard=true,combined=true})[value] then
        command='/usr/libexec/r76s/r76s-dns-manager set '..value
    elseif ({passwall=true,passwall2=true,smartdns=true})[kind] and (value=='0' or value=='1') then
        command='/usr/libexec/r76s/r76s-service-manager set '..kind..' '..value
    end
    if not command then http.status(400,'Invalid operation');return end
    local output=sys.exec(command..' 2>&1')
    require('luci.template').render('r76s_control/result',{output=output})
end

local function docker_root()
    if require("luci.dispatcher").context.authuser=="root" then return true end
    require("luci.http").status(403,"Forbidden")
    return false
end

function docker_page(error_message)
    if not docker_root() then return end
    local sys=require "luci.sys"
    require("luci.http").header("Cache-Control","private, no-store")
    local init="/etc/init.d/dockerd "
    require("luci.template").render("r76s_control/docker", {
        enabled=sys.call(init.."enabled >/dev/null 2>&1")==0,
        running=sys.call(init.."running >/dev/null 2>&1")==0,
        storage=sys.exec(init.."r76scheck 2>&1") or "",
        error_message=error_message
    })
end

function docker_action()
    if not docker_root() then return end
    local http=require "luci.http"
    local sys=require "luci.sys"
    local op=http.formvalue("op")
    if not ({start=true,stop=true,enable=true,disable=true})[op] then
        http.status(400,"Invalid Docker operation")
        return
    end
    local init="/etc/init.d/dockerd "
    if (op=="start" or op=="enable") and sys.call(init.."r76scheck >/dev/null 2>&1")~=0 then
        return docker_page("存储检查未通过，请检查挂载点及数据目录。")
    end
    if sys.call(init..op.." >/dev/null 2>&1")~=0 then
        return docker_page("操作失败，请查看系统日志中的 dockerd-init 记录。")
    end
    http.redirect(require("luci.dispatcher").build_url("admin","services","r76s_docker"))
end
