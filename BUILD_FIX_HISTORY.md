# R76S-V1.2.2 构建修复记录

## 2026-10-13：runner 磁盘耗尽

- 失败提交：`6a9a06451c0f5dc18148265e46193dc7b8ef4af8`。
- 失败运行：https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/38277594073。
- 编译结果：约 2 小时 21 分钟后 runner 报 `System.IO.IOException: No space left on device`，无法上传诊断附件。完整 GitHub 日志已下载；较早的下载重试、编译探测错误没有终止构建。
- 根因：约 18 GiB 可用空间不足以保存完整工具链与全部所需软件包的编译输出；失败发生在 sing-box 完成编译之前，暂无新的 sing-box 源码错误证据。
- 修改文件：`.github/workflows/r76s-v1.2-cloud.yml`、`build/local-arm64/candidate-inside.sh`、新增 `build/local-arm64/prepare-cloud-disk.py` 和 `build/local-arm64/tests/test_cloud_disk.py`。
- 修改原因：在创建固件构建环境前，清理一次性 runner 中固定 Android/.NET/Haskell 路径的已编译 SDK 二进制；保留源码和源码归档，不删除 OpenWrt 环境。提高云端两处空间检查至 32 GiB。
- 下一轮结果：提交 `c297efb`，运行 https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/38293970222 在容量检查处失败；二进制清理释放 12,921,634,816 字节，剩余 33,041,592 KiB（31.5 GiB），低于 32 GiB。编译尚未开始，无 artifact，日志已下载。
- 保持：iStore、PassWall、PassWall2、SmartDNS、AdGuard Home 与 friendlyarm_nanopi-r76s 目标；没有执行 make distclean 或删除项目源码。

## 2026-10-13：补充闲置工具二进制范围

- 修改文件：`build/local-arm64/prepare-cloud-disk.py`。
- 修改原因：新增固定 CodeQL、Swift、Haskell 缓存路径；继续只识别已编译二进制，保留源码与源码归档，不涉及固件构建环境。
- 编译结果：提交 `41299bb`，运行 https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/38295625584 通过空间检查并成功编译 sing-box 1.14.3、xray-core、SmartDNS、iStore、PassWall 和 PassWall2；350 分钟超时取消。日志与诊断 artifact 已下载，终止前仍在编译 Rust/LLVM 和主机 Node/V8，没有导致终止的源码编译错误。

## 2026-10-13：避免非必要 Rust/LLVM 和主机 Node 编译超时

- 修改文件：`config/R76S.config`、stage 11、stage 18、GitHub workflow；新增 `build/local-arm64/v12-node-host-hook.py` 与验证测试。
- 修改原因：明确关闭 PassWall2 默认开启的可选 Shadowsocks Rust 客户端/服务端；保留 PassWall2 的 Xray 和 sing-box 核心。主机 Node 使用与 feeds 精确匹配的官方 20.20.2 预编译发行版，替换仅 host 的编译/安装规则，目标固件规则不变。
- 验证：配置生成后检查 Rust 客户端/服务端未被重新选中；主机 Node 版本在构建规则中强校验。
- 编译结果：待下一轮 Actions 验证。

## R76S-V2.0.0 · Linux 7.3.9 · 2026-12-19

[Run 50497700495](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50497700495) 构建提交 `52094448240944810b72da95c497f8309c07b351`。已下载整个运行日志并通过 ZIP 完整性检查。七个前置任务通过。WeeChat 的 Kconfig 循环诊断后 make 继续，提交 `83ef897` 已修正其提供者选择。

- 15:31:18 UTC 完成 target/linux/compile。16:10:50 UTC 首个致命编译错误位于 gpio-button-hotplug.c 第 518 行。Linux 7.3.9 不再提供 GPIOF_ACTIVE_LOW。第 684、693 行的 platform_driver.remove_new 同样已移除。并行 LLVM 任务退出后 make world 于 17:45:06 UTC 返回 2。
- 修复沿用 `27f2427` 的 GPIO 输入申请、描述符极性处理和两个 remove 回调，补充错误指针检查。设备树描述符路径不变。重新在锁定的 OpenWrt 64900e75 源树上应用补丁并检查结果。
- 下一轮首先编译内核和 GPIO 驱动，检查 .ko 的 vermagic 后再执行完整 make。后续审计要求 APK 清单和两种根文件系统均有该驱动。保留原目标和全部功能，未发布任何镜像。

HARDWARE BOOT TESTED: NOT TESTED

## R76S-V2.0.0 · 第 46 轮 · 2026-12-19

[Run 50528918736](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50528918736) 基于 `1c8afd8b242ff93b745254afc7160930881f0081`。已下载全部作业日志并通过 ZIP 完整性检查。八个前置作业成功。主构建于 20:42:22 UTC 完成内核编译，20:43:03 UTC 通过 GPIO 模块的 Linux 7.3.9 vermagic 检查。

- [主作业 155911599899](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50528918736/job/155911599899) 在 22:10:11 UTC 链接成功 libatm.so.1.0.0。22:10:14 UTC 首次致命错误来自 linux-atm 2.5.2 的 src/test/isp.c 第 19 行，Linux 7.3.9 已无 linux/atmsvc.h。并行 Rust 主机工具编译结束后，23:18:40 UTC make world 返回 2。未生成完整镜像。
- 构建 PPP 和 PPPoE 时保留 libatm 开发头文件和目标库，按工具包选择决定是否进入独立 ATM 诊断工具的完整构建。V1.4.6 基线和当前配置均未选择这批工具。显式选择时仍走原构建，旧 SVC 接口在该路径上仍不兼容。未引入旧内核头文件。
- 在 64900e75 原始 OpenWrt 树验证补丁，核对散列匹配的 linux-atm 2.5.2 源文件，使用 Make 测试两种选择。下一轮在完整编译前检查 libatm、pppd 和 pppoe.so 的 AArch64 ELF 标识，在双镜像审计中复查 PPPoE 插件。修正下载目录，让下载文件实际进入已配置的缓存路径。
- 同轮后续开发已将 Docker Compose 纳入配置，干净镜像禁用 dockerd 自启动。启动保护默认只允许可执行、可写、可用空间至少 1 GiB 的独立 ext4 或已挂载 Btrfs 数据分区。升级保留 Docker 设置，容器数据目录不纳入系统配置包。容器卷须另行备份。相关固件行为待云编译及实机验证。

HARDWARE BOOT TESTED: NOT TESTED

## R76S-V2.0.0 · 第 47 轮 · 2026-12-19 UTC

[Run 50553666502](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50553666502) 对应 `9688f285d57e7354b6c4d06ce7ef6575007af763`。已下载整轮日志并通过 ZIP 完整性检查。八个前置作业成功。[主作业 155989030733](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50553666502/job/155989030733) 在 23:32:21 UTC 首次失败。生成的配置缺失 luci-app-store、luci-app-quickstart 和 luci-i18n-quickstart-zh-cn。插件审计已阻止继续构建。尚未运行 libatm 和 PPPoE 编译检查。

- 用锁定的十个 feed 和移植后的 OpenWrt 64900e75 在无网络 Linux 容器复现三个缺失项。生成的 Kconfig 中 iStore 通过 GNU tar 继承了 `depends on !(PACKAGE_TAR_XZ) || PACKAGE_xz-utils`。TAR_XZ 默认开启，父项 xz-utils 未选中，随后依赖商店的 QuickStart 界面和中文包一并消失。
- 增加 xz-utils。重新运行 make defconfig 后启用的 CONFIG_PACKAGE 选项从 451 增至 465，没有移除原有选项。连续两次解析结果相同，86 项基线检查通过。新审计同时要求商店、QuickStart 及依赖包完整入镜，单独验证 TAR_XZ 开关。上述配置结果不代表 APK 编译、安装或设备启动成功。
- [独立 RAM 恢复内核作业 155988900350](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50553666502/job/155988900350) 产出 16,195,592 字节的 ARM64 Image。下载后复核两个 SHA256、内嵌配置和存储隔离检查通过。Image SHA256 为 `4af3fa414c540306c04e44770ac0ad67e2a0f14ca2942055bcf681d267161f2b`。未完成恢复 FIT 和完整固件交付。

HARDWARE BOOT TESTED: NOT TESTED

## R76S-V2.0.0 · 第 48 轮 · 2026-12-20 UTC

[Run 50556056188](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50556056188) 对应 `7f158b0a23b9b666b35ac04f17dc8db0de3d9993`。已下载全轮日志并验证 ZIP 完整性。[主作业 155996396956](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50556056188/job/155996396956) 的 113,713 行日志确认 00:05:34 通过 iStore、QuickStart、TAR_XZ 及 86 项插件配置检查，00:52:07 通过 GPIO 检查，00:52:22 完成 linux-atm 编译。

- 00:52:42 首个致命错误为 kmod-lib-raid6 打包时找不到 lib/raid6/raid6_pq.ko。PPP 目标的内核包依赖失败，尚未完成 PPPoE ELF 验证和完整镜像构建。
- 对照此轮内核链接输出、Linux 7.3.9 的 Kbuild 与 OpenWrt 模块清单，修正 lib/raid/raid6/raid6_pq.ko、lib/raid/xor/xor.ko 和 lib/crc/crc-ccitt.ko 三处路径。ARM64 的 NEON 实现已链接进 xor.ko。已在全新检出的 64900e75 源树上验证补丁应用和路径。
- 显式选择 Btrfs，在 PPP 前单独构建内核模块包并检查四个 APK。双镜像审计增加对应的清单、ARM64 模块和内核版本检查。云端重新打包和入镜结果待验证。

HARDWARE BOOT TESTED: NOT TESTED

## 第 49 轮

[Run 50576088894](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50576088894) 基于 5f55b7b。已下载完整日志并验证 ZIP。GPIO 检查通过，随后内核包打包首次失败，旧路径 lib/crc16.ko 不存在。Linux 7.3.9 的 CRC16 位于 lib/crc/crc16.ko。修复路径并增加双镜像检查。PPPoE 与完整镜像尚未完成。

HARDWARE BOOT TESTED: NOT TESTED

## 第 50 轮

[Run 50582649857](https://github.com/Taipeione/iStoreOS-R76S-Custom/actions/runs/50582649857) 完整日志已下载并通过 ZIP 校验。GPIO 检查通过后，首次失败为 ip_tables.ko 缺失。Linux 7.3.9 的 Makefile 用 IP_NF_IPTABLES_LEGACY 控制该模块，IPv6 同理。原规则仅检查父配置。修复父配置与 legacy 模块映射，启用内核 legacy 支持以保留 iptables 功能。

新增内核模块预检，读取 OpenWrt 展开的选中包规则、最终内核配置、modules.order、modules.builtin、模块 ELF 和 ABI。报告汇总异常并阻止后续打包，保留诊断产物。工具链和下载缓存键增加源码锁及移植脚本哈希。新镜像尚未生成，实机尚未测试。

HARDWARE BOOT TESTED: NOT TESTED
