# NanoPi R76S · R76S-V2.0.0

开发目标为官方 OpenWrt 25.12.6、Linux 7.3.9、rockchip/armv8 和 APK。开发中的镜像不可用于生产。HARDWARE BOOT TESTED: NOT TESTED

[功能对照](R76S-V2.0.0-FEATURE-MATRIX.md) · [长期分支和发布规则](AGENTS.md) · [历史分区研究](docs/R76S-V2.0.0-GPT-ADAPTATION.md)

开发分支为 codex/r76s-v2.0.0-full-preservation。每版只启用一个同名工作流，失败在原版本修复。审计通过才合并 main，完整保留 Git 和发布历史。旧 R76S-V2.0.0 标签和 R76S-stable 指针禁止改写。当前不支持从 V1.4.6 直接升级。历史报告、候选包和旧版实测结论只用于回归对照。

[配置迁移说明](docs/R76S-V2.0.0-MIGRATION.md)包含预检、备份、导入范围和未验证的恢复边界。GitHub Actions 是交付构建入口。本地 Docker 仅作编译验证，使用全新工作目录并锁定 root 账户，禁止刷入或发布本地输出。
