module("luci.controller.r76s_updater", package.seeall)
-- R76S_UPDATER_UI_PATCH=4

local http = require "luci.http"
local sys = require "luci.sys"
local fs = require "nixio.fs"
local nixio = require "nixio"
local jsonc = require "luci.jsonc"

local VERIFY_STATE = "/tmp/r76s-ota-verify.state"
local META_FILE = "/tmp/r76s-ota.meta"
local FIRMWARE = "/tmp/firmware.img"
local INSTALL_UI_LOCK = "/tmp/r76s-ota-install-ui.lock"

function index()
    local root = entry({"admin", "system", "r76s_updater"}, firstchild(), _("R76S 在线升级"), 91)
    root.dependent = false

    local fw = entry({"admin", "system", "r76s_updater", "firmware"}, call("action_firmware"), _("固件升级"), 10)
    fw.dependent = false
    entry({"admin","system","r76s_updater","gpt"}, post("api_gpt")).leaf = true

    local comp = entry({"admin", "system", "r76s_updater", "components"}, call("action_components"), _("组件升级"), 20)
    comp.dependent = false

    entry({"admin", "system", "r76s_updater", "api", "status"}, call("api_status")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "check"}, post("api_check")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "download"}, post("api_download")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "tf_identity"}, post("api_tf_identity")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "upload"}, post("api_upload")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "verify"}, post("api_verify")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "install"}, post("api_install")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "channel"}, post("api_channel")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "backup"}, post("api_backup")).leaf = true
    entry({"admin", "system", "r76s_updater", "api", "restore"}, post("api_restore")).leaf = true

    -- Keep the old component-updater URL usable after moving the UI under System.
    local legacy = entry({"admin", "services", "r76s_updater"}, alias("admin", "system", "r76s_updater", "components"), nil)
    legacy.dependent = false
end

local function trim(s)
    return (s or ""):gsub("^%s+", ""):gsub("%s+$", "")
end

local function readfile(path)
    return fs.readfile(path) or ""
end

local function run_with_rc(cmd)
    local marker = "__R76S_RC__"
    local out = sys.exec("(" .. cmd .. "); rc=$?; printf '\\n" .. marker .. "%s\\n' \"$rc\"") or ""
    local rc = tonumber(out:match("\n" .. marker .. "(%d+)%s*$")) or 255
    out = out:gsub("\n" .. marker .. "%d+%s*$", "")
    return rc, trim(out)
end

local function release_ui_install_lock()
    fs.remove(INSTALL_UI_LOCK .. "/pid")
    fs.rmdir(INSTALL_UI_LOCK)
end

local function acquire_ui_install_lock()
    if fs.mkdir(INSTALL_UI_LOCK) then
        local ok, pid = pcall(function() return nixio.getpid() end)
        fs.writefile(INSTALL_UI_LOCK .. "/pid", tostring(ok and pid or 0) .. "\n")
        return true
    end
    local pid = trim(readfile(INSTALL_UI_LOCK .. "/pid")):match("^(%d+)$")
    if pid and fs.access("/proc/" .. pid .. "/cmdline") then
        return false
    end
    release_ui_install_lock()
    if not fs.mkdir(INSTALL_UI_LOCK) then return false end
    local ok, newpid = pcall(function() return nixio.getpid() end)
    fs.writefile(INSTALL_UI_LOCK .. "/pid", tostring(ok and newpid or 0) .. "\n")
    return true
end

local function release_info()
    local text = readfile("/etc/openwrt_release")
    local release = text:match("DISTRIB_RELEASE='([^']*)'") or "unknown"
    local revision = text:match("DISTRIB_REVISION='([^']*)'") or "unknown"
    local target = text:match("DISTRIB_TARGET='([^']*)'") or "unknown"
    return {
        release = release,
        kernel = trim(readfile("/proc/sys/kernel/osrelease")),
        revision = revision,
        target = target,
        key = release .. "-" .. revision
    }
end

local function selected_channel()
    return "stable"
end

local function channel_label(channel)
    return "稳定版"
end

local function latest_info()
    if fs.access("/usr/share/r76s/ota-public.pem") then
        local m = jsonc.parse(readfile("/tmp/r76s-ota/latest.json"))
        if type(m) == "table" and m.checked == true and m.current == release_info().revision then
            return m
        end
    end
    return { checked = false }
end

local function boot_info()
    -- /dev/root is often an alias. Resolve the mounted SquashFS by major:minor.
    local unknown = {device="",path="未知",medium="未知",rom="未知",safe=false}
    local result
    for line in readfile("/proc/self/mountinfo"):gmatch("[^\r\n]+") do
        local id, mnt = line:match("^%d+ %d+ (%d+:%d+) %S+ (%S+) ")
        if id and (mnt=="/rom" or mnt=="/") and line:find(" - squashfs ",1,true) then
            if result then return unknown end
            local event = readfile("/sys/dev/block/"..id.."/uevent")
            local dev, part = ("\n"..event.."\n"):match("\nDEVNAME=(mmcblk%d+)p(%d+)\n")
            if not dev then return unknown end
            local kind = trim(readfile("/sys/class/block/"..dev.."/device/type"))
            local medium = kind=="MMC" and "eMMC" or (kind=="SD" and "TF" or "未知")
            result={device=dev,path="/dev/"..dev,medium=medium,rom="/dev/"..dev.."p"..part,
                    safe=kind=="MMC" and part=="2"}
        end
    end
    return result or unknown
end

local function parse_verify_state()
    local state = {}
    for line in readfile(VERIFY_STATE):gmatch("[^\r\n]+") do
        local k, v = line:match("^([%w_]+)=(.*)$")
        if k then state[k] = v end
    end
    return state
end

local function save_verify_state(state)
    local lines = {
        "sha256=" .. (state.sha256 or "not_checked"),
        "metadata=" .. (state.metadata or "not_checked"),
        "ota_signature=" .. (state.ota_signature or "not_checked"),
        "sysupgrade=" .. (state.sysupgrade or "not_checked"),
        "target_sha=" .. (state.target_sha or ""),
        "actual_sha=" .. (state.actual_sha or "")
    }
    fs.writefile(VERIFY_STATE, table.concat(lines, "\n") .. "\n")
end

local function last_percent(text)
    local p = nil
    for n in (text or ""):gmatch("([0-9]+%.?[0-9]*)%%") do
        p = tonumber(n)
    end
    if p and p > 100 then p = 100 end
    return p
end

local function download_info(latest)
    local firmware_exists = fs.access(FIRMWARE) and true or false
    local part_exists = fs.access("/tmp/firmware.img.part") and true or false
    local progress_exists = fs.access("/tmp/firmware.img.progress") and true or false
    local sum_file = trim(readfile("/tmp/firmware.img.sha256sum"))
    local progress_text = readfile("/tmp/firmware.img.progress")
    local transaction = jsonc.parse(readfile("/tmp/r76s-ota/state.json")) or {}
    local partial_stat = part_exists and fs.stat("/tmp/firmware.img.part") or nil
    local downloaded_bytes = partial_stat and partial_stat.size or 0
    local total_bytes = tonumber(transaction.size) or 0
    local elapsed = 0
    if tonumber(transaction.started_at) then
        elapsed = math.max(0, os.time() - tonumber(transaction.started_at))
    end
    local speed = elapsed > 0 and downloaded_bytes / elapsed or 0
    local eta = speed > 0 and math.max(0, total_bytes - downloaded_bytes) / speed or 0
    local function mb(value) return string.format("%.1f", (value or 0) / 1024 / 1024) end
    local function duration(value)
        value = math.floor(value or 0)
        if value < 60 then return tostring(value) .. " 秒" end
        return tostring(math.floor(value / 60)) .. " 分 " .. tostring(value % 60) .. " 秒"
    end
    local percent = last_percent(progress_text) or 0
    local state = "idle"
    local message = "尚未下载"

    if firmware_exists and sum_file ~= "" and latest.sha256 ~= "" and sum_file == latest.sha256 then
        state = "done"
        percent = 100
        message = "下载完成"
    elseif transaction.phase == "failed" and transaction.operation == "download" then
        state = "failed"
        message = transaction.message or "下载失败，请重试"
    elseif part_exists then
        state = "downloading"
        if total_bytes > 0 then
            percent = math.min(99.9, downloaded_bytes * 100 / total_bytes)
            message = "已下载 " .. mb(downloaded_bytes) .. " / " .. mb(total_bytes) .. " MB；速度 " ..
                mb(speed) .. " MB/s；预计剩余 " .. duration(eta) .. "；正在续传"
        else
            message = "正在下载或续传"
        end
    elseif progress_exists then
        state = "failed"
        message = trim(progress_text:match("([^\r\n]+)%s*$") or "下载失败")
    elseif firmware_exists then
        state = "downloaded"
        message = "固件文件已存在，等待校验"
    end

    local st = firmware_exists and fs.stat(FIRMWARE) or nil

    return {
        state = state,
        message = message,
        percent = percent,
        firmware_exists = firmware_exists,
        size = st and st.size or downloaded_bytes,
        total = total_bytes,
        speed = speed,
        elapsed = elapsed,
        eta = eta
    }
end

local function install_info(current)
    local uci = require("uci").cursor()
    local function state(k) return uci:get("r76s_ota_state","state",k) end
    local progress = jsonc.parse(readfile("/tmp/r76s-ota/state.json")) or {}
    local phase = progress.phase
    local target = state("target_version")
    local result = trim(readfile("/tmp/r76s-ota-result"))
    local pending = state("pending") == "1"
    local step
    if fs.access("/tmp/r76s-ota/handoff-failed") then
        step = "handoff_failed"
    elseif phase == "preserving" or phase == "backing_up" or phase == "backup_verified" or
           phase == "prepared" or phase == "launching" or phase == "flashing" then
        step = phase
    elseif pending then
        step = result ~= "" and result or "postboot"
    elseif state("phase") == "complete" and target and state("observed_version") == target and
           state("observed_kernel") == current.kernel and current.revision == target and
           state("source_boot") and state("observed_boot") and state("source_boot") ~= state("observed_boot") then
        step = "complete"
    elseif state("phase") == "failed" or (phase == "failed" and progress.operation == "install") then
        step = "failed"
    end
    return {phase=step or "idle", target=target, pending=pending,
            busy=pending or (step ~= nil and step ~= "complete" and step ~= "failed")}
end

local function build_status()
    local current = release_info()
    local channel = selected_channel()
    local install = install_info(current)
    local latest = latest_info()
    local boot = boot_info()
    local download = download_info(latest)
    local verify = parse_verify_state()

    local checked = latest.checked and true or false
    local is_latest = checked and current.key == latest.key or false
    local update_available = checked and latest.newer == true
    local key_ready = fs.access("/usr/share/r76s/ota-public.pem") and true or false
    if not checked or verify.target_sha ~= latest.sha256 or
       (verify.sha256 == "pass" and verify.actual_sha ~= latest.sha256) then verify = {} end
    local status_text = "尚未检查"

    if not key_ready then
        status_text = "缺少独立 V2 验签公钥，在线更新已停用"
    elseif checked then
        if is_latest then
            status_text = "已是最新版"
        elseif update_available then
            status_text = "发现新版本 " .. latest.revision
        else
            status_text = "通道版本较旧，已阻止降级"
        end
    end

    if download.state == "downloading" then
        status_text = "正在下载固件"
    elseif download.state == "done" and verify.sysupgrade ~= "pass" then
        status_text = "下载完成，正在等待安全校验"
    elseif verify.sha256 == "pass" and verify.ota_signature == "pass" and verify.sysupgrade == "pass" then
        if not boot.safe then
            status_text = "当前启动介质不支持在线安装"
        elseif update_available then
            status_text = "固件已通过安全校验，可以安装"
        elseif is_latest then
            status_text = "已是最新版 · 镜像校验通过"
        else
            status_text = "当前版本镜像校验通过"
        end
    end

    return {
        current = current,
        key_ready = key_ready,
        install = install,
        refresh_error = tonumber(readfile("/tmp/r76s-ota/refresh-error")),
        auto_check = require("uci").cursor():get("r76s","main","auto_check") ~= "0",
        channel = channel,
        channel_label = channel_label(channel),
        latest = latest,
        boot = boot,
        download = download,
        verify = {
            sha256 = verify.sha256 or "not_checked",
            metadata = verify.metadata or "not_checked",
            ota_signature = verify.ota_signature or "not_checked",
            sysupgrade = verify.sysupgrade or "not_checked"
        },
        checked = checked,
        is_latest = is_latest,
        update_available = update_available,
        status_text = status_text,
        can_install = not install.busy and update_available and boot.safe and download.state == "done" and verify.sha256 == "pass" and verify.metadata == "pass" and verify.ota_signature == "pass" and verify.sysupgrade == "pass"
    }
end

local function json_reply(data)
    http.prepare_content("application/json")
    http.write(jsonc.stringify(data))
end

local function verify_image()
    local latest = latest_info()
    local result = {
        ok = false,
        target_sha = latest.sha256,
        sha256 = "fail",
        metadata = "fail",
        ota_signature = "fail",
        sysupgrade = "fail",
        message = ""
    }

    if not fs.access(FIRMWARE) then
        result.message = "未找到 /tmp/firmware.img，请先下载固件。"
        save_verify_state(result)
        return result
    end

    if not latest.checked or latest.sha256 == "" then
        result.message = "没有有效的 OTA 版本信息，请先检查更新。"
        save_verify_state(result)
        return result
    end

    local actual = trim(sys.exec("sha256sum " .. FIRMWARE .. " 2>/dev/null | awk '{print $1}'"))
    result.actual_sha = actual

    if actual == "" or actual ~= latest.sha256 then
        result.message = "SHA256 校验失败。"
        save_verify_state(result)
        return result
    end
    result.sha256 = "pass"

    fs.remove(META_FILE)
    local meta_rc = run_with_rc("fwtool -q -i " .. META_FILE .. " " .. FIRMWARE .. " >/dev/null 2>&1")
    local meta = readfile(META_FILE)
    if meta_rc ~= 0 or meta == "" or not meta:find('"friendlyarm,nanopi-r76s"', 1, true) or not meta:find('"rockchip/armv8"', 1, true) then
        result.message = "固件 metadata 校验失败。"
        save_verify_state(result)
        return result
    end
    result.metadata = "pass"

    local signature_rc, signature_out = run_with_rc("/usr/libexec/r76s/r76s-ota verify 2>&1")
    if signature_rc ~= 0 then
        result.message = "OTA 签名、版本或启动盘预检未通过：" .. (signature_out ~= "" and signature_out or ("RC=" .. signature_rc))
        save_verify_state(result)
        return result
    end
    result.ota_signature = "pass"

    local test_rc, test_out = run_with_rc("/sbin/sysupgrade -T " .. FIRMWARE .. " 2>&1")
    if test_rc ~= 0 then
        result.message = "sysupgrade 镜像兼容性检查失败：" .. (test_out ~= "" and test_out or ("RC=" .. test_rc))
        save_verify_state(result)
        return result
    end

    result.sysupgrade = "pass"
    result.ok = true
    result.message = "SHA256、metadata、OTA 签名、sysupgrade -T 全部通过。"
    save_verify_state(result)
    return result
end

function action_firmware()
    local template = require "luci.template"
    template.render("r76s_updater/index")
end

local valid = {
    passwall=true, passwall2=true, ['xray-core']=true, ['sing-box']=true,
    ['chinadns-ng']=true, smartdns=true, adguardhome=true, ['dnsmasq-full']=true,
    wireguard=true, ddns=true, upnp=true, docker=true, istore=true,
    quickstart=true, ['r76s-status']=true, ['r76s-updater']=true, ['r76s-health']=true
}

local function rows_from_tsv(text)
    local rows = {}
    for line in (text or ""):gmatch("[^\r\n]+") do
        local a,b,c,d,e,f,g,h,i,j,k = line:match("^([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t([^\t]*)\t(.*)$")
        if a then rows[#rows+1] = {id=a, name=b, category=c, current=d, remote=e, installed=f, running=g, autostart=h, backup=i, update=j, message=k} end
    end
    return rows
end

function action_components()
    local template = require "luci.template"
    local message = nil
    local action = http.formvalue("action")
    local id = http.formvalue("id")

    if valid[id] and (action == "update" or action == "restart" or action == "log") then
        message = sys.exec("/usr/libexec/r76s/r76s-component-updater " .. action .. " " .. id .. " 2>&1")
    end

    local mode = (http.formvalue("check") or http.formvalue("checkid")) and "check" or "status"
    local check_id = http.formvalue("checkid")
    local target = (check_id and valid[check_id]) and check_id or "all"
    local out = sys.exec("/usr/libexec/r76s/r76s-component-updater " .. mode .. " " .. target .. " 2>&1")
    template.render("r76s_updater/components", { rows=rows_from_tsv(out), result=message })
end

function api_status()
    json_reply({ ok=true, status=build_status() })
end

function api_channel()
    local channel = http.formvalue("channel") or ""
    if channel ~= "stable" then
        json_reply({ok=false, message="R76S-V2 只支持本项目独立的正式稳定 OTA 通道。", status=build_status()})
        return
    end

    local rc, out = run_with_rc("/usr/libexec/r76s/r76s-ota channel " .. channel .. " 2>&1")
    if rc == 0 then
        fs.remove(VERIFY_STATE)
        fs.remove(META_FILE)
    end
    json_reply({
        ok = rc == 0,
        rc = rc,
        channel = selected_channel(),
        output = out,
        status = build_status()
    })
end

function api_check()
    local rc, out = run_with_rc("/usr/libexec/r76s/r76s-ota check 2>&1")
    local success = (rc == 0)
    json_reply({
        ok = success,
        rc = rc,
        output = out,
        status = build_status()
    })
end

function api_download()
    if latest_info().newer ~= true then
        json_reply({ok=false,output="请先检查可用的新版本。",status=build_status()})
        return
    end

    fs.remove(VERIFY_STATE)
    fs.remove(META_FILE)

    -- The large transfer runs in the backend transaction.  Return immediately
    -- so LuCI can poll the .part file and render progress/resume information.
    local rc, out = run_with_rc("( /usr/libexec/r76s/r76s-ota download >/tmp/r76s-ota-download.log 2>&1 ) </dev/null >/dev/null 2>&1 &")
    json_reply({
        ok = rc == 0,
        rc = rc,
        output = out,
        status = build_status()
    })
end

-- The client supplies file contents only. Ignore every original filename.
-- LuCI may replay already parsed multipart parts from its temporary handles.
local function receive_bundle(dir,limit)
    local parts = {
        firmware={path=dir.."/image",limit=limit},
        metadata={path=dir.."/ota.json",limit=65536},
        signature={path=dir.."/ota.json.sig",limit=65536}
    }
    local result, message
    local ok = pcall(function()
        http.setfilehandler(function(meta,chunk,eof)
            local part=assert(meta and parts[meta.name])
            assert(not part.done)
            chunk=chunk or ""
            part.size=(part.size or 0)+#chunk
            assert(part.size<=part.limit)
            if not part.file then part.file=assert(io.open(part.path,"wb")) end
            assert(part.file:write(chunk))
            if eof then
                assert(part.file:close())
                part.file=nil
                part.done=true
            end
        end)
        http.formvalue("token")
        for _,part in pairs(parts) do assert(part.done and part.size>0) end
        local rc,out=run_with_rc("/usr/libexec/r76s/r76s-ota import "..dir.." 2>&1")
        result=rc==0
        message=result and "本地固件已通过预检。核对版本和 SHA256 后再确认安装。" or out
    end)
    for _,part in pairs(parts) do
        if part.file then pcall(function() part.file:close() end) end
        fs.unlink(part.path)
    end
    fs.rmdir(dir)
    if not ok then return false,"请检查三份文件是否齐全、大小和临时空间是否符合要求。" end
    return result,message
end

local function authorized()
    local ctx=require("luci.dispatcher").context
    if ctx.authuser=="root" and ctx.authtoken and ctx.authtoken~="" and
       http.formvalue("token")==ctx.authtoken then return true end
    http.status(403,"Forbidden")
    return false
end

function api_tf_identity()
    if not authorized() then return end
    http.header("Cache-Control", "private, no-store")
    local boot=boot_info()
    if boot.medium~="TF" then
        json_reply({ok=false,message="当前系统未识别到 TF 根分区，请停止测试。"})
        return
    end
    local rc,out=run_with_rc("/usr/libexec/r76s/gpt.py tf-identity 2>/dev/null")
    local info=rc==0 and jsonc.parse(out)
    if type(info)~="table" or info.medium~="TF" or info.device~=boot.device.."p2" or
       boot.rom~="/dev/"..info.device or type(info.partuuid)~="string" then
        json_reply({ok=false,message="无法核对 TF 分区、系统版本或 PARTUUID，请停止测试。"})
        return
    end
    json_reply({ok=true,message="当前只读根分区来自 TF 卡 · "..info.device..
        " · PARTUUID="..info.partuuid.." · "..info.version.." · Linux "..info.kernel..
        "。此结果不能确认引导程序来源或断电恢复能力。"})
end

function api_upload()
    if not authorized() then return end
    http.header("Cache-Control", "private, no-store")
    local status=build_status()
    if not status.key_ready or not status.boot.safe or status.install.busy or
       fs.access("/tmp/r76s-ota/lock") or fs.access(INSTALL_UI_LOCK) then
        json_reply({ok=false,message="请确认已配置 V2 公钥、从兼容的 eMMC 启动且没有其他升级任务。"})
        return
    end
    local free=tonumber(sys.exec("df -Pk /tmp | awk 'END {print $4}'")) or 0
    local limit=math.min(1024*1024*1024-1,math.floor((free*1024-32*1024*1024)/2))
    local length=tonumber(http.getenv("CONTENT_LENGTH"))
    if limit<=0 or not length or length<=0 or length>limit+147456 then
        json_reply({ok=false,message="上传大小不符合要求或临时空间不足。"})
        return
    end
    local dir=trim(sys.exec("umask 077; mktemp -d /tmp/r76s-upload.XXXXXXXX"))
    if not dir:match("^/tmp/r76s%-upload%.%w%w%w%w%w%w%w%w$") then
        http.status(503,"Temporary storage unavailable")
        return
    end
    local ok,message=receive_bundle(dir,limit)
    json_reply({ok=ok,message=message,status=build_status()})
end

function api_verify()
    local result = verify_image()
    json_reply({ ok=result.ok, verify=result, status=build_status() })
end

-- R76S_V14_OTA_BACKEND: all install checks are serialized by the signed backend.
-- R76S_V12_OTA_HARDENING: preserve/flash sequencing is owned by r76s-ota.
function api_install()
    if not authorized() then return end
    if not acquire_ui_install_lock() then
        json_reply({ok=false, message="升级请求正在处理中，请勿重复点击；请稍候查看状态。", status=build_status()})
        return
    end

    local ok, response = pcall(function()
        local latest = latest_info()
        local boot = boot_info()

        if not latest.checked or latest.newer ~= true then
            return {ok=false, message="当前已经是最新版，不执行重复刷写。"}
        end

        if not boot.safe then
            return {ok=false, message="仅支持已核验的 eMMC 第 2 分区 SquashFS 系统，当前已阻止升级。"}
        end

        local digest,version=http.formvalue("sha256"),http.formvalue("version")
        if type(digest)~="string" or #digest~=64 or not digest:match("^%x+$") or
           type(version)~="string" or not version:match("^R76S%-V2%.%d+%.%d+$") or
           digest~=latest.sha256 or version~=latest.revision then
            return {ok=false,message="固件已变化，请重新检查并确认目标镜像。"}
        end
        local verified = verify_image()
        if not verified.ok then
            return {ok=false, message=verified.message, status=build_status()}
        end

        -- The signed backend repeats manifest, device, state-preservation and
        -- boot-disk checks before any flash operation.
        local launch_rc, launch_out = run_with_rc("/usr/libexec/r76s/r76s-ota install "..digest.." "..version.." 2>&1")
        return {
            ok = launch_rc == 0,
            message = launch_rc == 0 and
                ("升级已启动，目标为当前启动盘 " .. boot.medium .. " (" .. boot.path .. ")。设备将自动重启。") or
                (launch_out ~= "" and launch_out or "升级未启动，已保留当前配置。")
        }
    end)
    release_ui_install_lock()
    if not ok then
        json_reply({ok=false, message="升级事务异常，已释放锁并保留诊断日志。"})
    else
        json_reply(response)
    end
end

function api_backup()
    local ctx=require("luci.dispatcher").context
    if ctx.authuser~="root" or not ctx.authtoken or http.formvalue("token")~=ctx.authtoken then
        http.status(403,"Forbidden")
        return
    end
    local dir=trim(sys.exec("umask 077; mktemp -d /tmp/r76s-backup.XXXXXXXX"))
    if not dir:match("^/tmp/r76s%-backup%.%w+$") then http.status(503,"Storage unavailable"); return end
    local backup=dir.."/backup.tar.gz"
    local ok,data=pcall(function()
        local rc=run_with_rc("umask 077; /sbin/sysupgrade -b "..backup.." && tar -tzf "..backup.." >/dev/null")
        assert(rc==0)
        local content=fs.readfile(backup)
        assert(content and #content>0)
        return content
    end)
    fs.unlink(backup)
    fs.rmdir(dir)
    if not ok then
        json_reply({ok=false, message="配置备份生成失败，请查看系统日志。"})
        return
    end
    http.header("Cache-Control", "private, no-store")
    http.prepare_content("application/gzip")
    http.header("Content-Disposition", 'attachment; filename="R76S-config-backup.tar.gz"')
    http.write(data)
end

function api_restore()
    local ctx=require("luci.dispatcher").context
    if ctx.authuser~="root" or not ctx.authtoken then
        http.status(403,"Forbidden")
        return
    end
    local dir=trim(sys.exec("umask 077; mktemp -d /tmp/r76s-migrate.XXXXXXXX"))
    if not dir:match("^/tmp/r76s%-migrate%.%w+$") then http.status(503,"Storage unavailable"); return end
    local archive=dir.."/backup.tar.gz"
    local file=io.open(archive,"wb")
    local size,bad,done=0,false,false
    local ok,message=pcall(function()
        assert(file)
        http.setfilehandler(function(meta,chunk,eof)
            if done or not meta or meta.name~="backup" then bad=true end
            size=size+#(chunk or "")
            if size>16777216 then bad=true end
            if not bad and chunk and not file:write(chunk) then bad=true end
            if eof then done=true end
        end)
        local mode=http.formvalue("mode")
        assert(http.formvalue("token")==ctx.authtoken and (mode=="apply" or mode=="preview"))
        assert(file:close())
        file=nil
        assert(not bad and done and size>0)
        if mode=="apply" then assert(http.formvalue("confirm")=="1") end
        local rc,out=run_with_rc("/usr/libexec/r76s/r76s-config-restore-selective "..mode.." "..archive.." 2>&1")
        assert(rc==0)
        if mode=="preview" then return "预检清单，未写入设备配置。\n"..out end
        return "配置已迁移。原配置保护备份在 /tmp/r76s-pre-restore-backup.tar.gz，重启前请妥善保存。"
    end)
    if file then file:close() end
    fs.unlink(archive)
    fs.rmdir(dir)
    http.header("Cache-Control", "private, no-store")
    http.prepare_content("text/plain; charset=utf-8")
    http.write(ok and message or "已阻止迁移或恢复失败。请检查授权、备份内容和设备日志。")
end

function api_gpt()
    local ctx = require("luci.dispatcher").context
    if ctx.authuser ~= "root" or not ctx.authtoken then
        http.status(403, "Forbidden")
        return
    end
    local dir = trim(sys.exec("umask 077; mktemp -d /tmp/r76s-gpt.XXXXXXXX"))
    if not dir:match("^/tmp/r76s%-gpt%.%w+$") then http.status(503,"Temporary storage unavailable"); return end
    local path = dir .. "/image"
    local free = tonumber(sys.exec("df -Pk /tmp | awk 'END {print $4}'")) or 0
    local limit = math.min(256*1024*1024,free*1024-96*1024*1024)
    local file = io.open(path,"wb")
    local size, bad, done = 0, false, false
    local ok, message = pcall(function()
        assert(file)
        http.setfilehandler(function(meta,chunk,eof)
            if done or meta.name ~= "image" then bad=true end
            size = size + #(chunk or "")
            if size > limit then bad=true end
            if not bad and chunk and not file:write(chunk) then bad=true end
            if eof then done=true end
        end)
        local mode = http.formvalue("mode")
        assert(http.formvalue("token")==ctx.authtoken and (mode=="keep" or mode=="clean"))
        assert(file:close())
        file=nil
        assert(not bad and done and size>0)
        local rc, out = run_with_rc("/usr/libexec/r76s/gpt.py verify "..path.." "..mode)
        assert(rc==0)
        return out
    end)
    if file then file:close() end
    fs.unlink(path)
    fs.rmdir(dir)
    http.header("Cache-Control", "private, no-store")
    http.prepare_content("text/plain; charset=utf-8")
    http.write(ok and message or "预检失败，未写入。请检查授权、存储布局、空间和签名。")
end
