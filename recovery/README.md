# R76S-V2.0.0 RAM Recovery

CANDIDATE_STATIC_ONLY
HARDWARE BOOT TESTED: NOT TESTED
RELEASE_ELIGIBLE: NO

仅供断网实验室静态检查。禁止把本文件交给 LuCI、RKDevTool 或生产设备。
在解压目录执行 `sha256sum -c SHA256SUMS`。FIT 的 SHA256 只检测损坏，不能替代可信签名。

FriendlyARM uboot-rockchip 52441a9e0669a4282dde60e807f4b95a150441e4 的
arch/arm/mach-rockchip/fit.c 在非 Android A/B 的恢复模式查找 recovery。
参数表 p7 容量 32 MiB。普通启动失败能否进入该模式尚无证据。
复用同一次构建中已校验的 DTB、musl、BusyBox 和 RTL8125 固件，启动时不加载 p6/p8。
内核强制 rdinit=/init，不提供 MMC 块设备、MTD 或 spidev。
未验证 ROM 到 FIT 的信任链、地址重定位及厂商固件的实际分支行为。

公开镜像不含凭据，不启动网络服务。离线实验需在私有临时工作区将专属
server.pem、server.key、client.pem 放入 initramfs 根目录再封装，不能上传私钥。
服务端证书须包含 192.168.50.1 的 IP SAN，测试电脑预先信任签发者，
浏览器持有独立客户端证书及其私钥，客户端仅发送固定的叶证书。
只接一根隔离网线，先确认 eth0 与物理端口对应，禁止连接 WAN 或家庭网络。
测试电脑使用 192.168.50.2/24，无网关，访问 https://192.168.50.1/。
缺少证书、证书不符、错误来源均不应接受上传。

上传 ZIP 仅含 metadata、signature、boot.img、rootfs.img。metadata 是
project=taipeione.r76s.openwrt.v2、device=friendlyarm,nanopi-r76s、kernel=7.3.9、layout=r76s-gpt-v1、
scope=RECOVERY 及 sha256 文件映射的 JSON。使用项目 OTA 公钥验证原始
JSON 字节的 Ed25519 签名。验签仅绑定两个载荷，不证明内核 ABI 或可启动性。
保留和清空均只返回预检结果。/tmp/status 只在 RAM 内记录状态，断电即丢失。
没有持久化事务、自动回滚或刷写能力。

非生产测试依次确认独立入口、p6/p8 不可用时冷启动、双端口隔离、
认证拒绝、完整尺寸上传及内存水位、反复断电后重新进入恢复环境、
GPT 及非目标分区前后哈希不变。未取得这些记录前保持写入关闭。
