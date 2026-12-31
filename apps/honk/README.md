# Honk（iStoreOS 25.12）

基于 eBPF 的透明代理与分流工具。运行包包含 honk-core、Doona、LuCI 配置页、简体中文翻译及 procd 服务。`app-meta-honk` 只负责软件中心描述、图标与主包依赖。更新由 iStore 分发，安装脚本不会添加外部软件源、公钥或下载可执行文件。

## 安装和使用

- 面向 x86_64、aarch64_generic 的 APK 固件，不发布给 24.10 或 IPK。需 Linux 6.12、内置 BTF、cgroup v2 和匹配当前内核的 BPF、veth、nftables 与 NFQUEUE 模块。不是每个 ARM64 固件都具备这些条件。
- 与其他来源的 `honk`、`luci-app-honk` 或 `honk-istore` 不应混装。迁移前先备份 `/etc/config/honk` 和 `/etc/honk/`，停用旧服务并卸载旧包。不要强制覆盖。配置和数据库可能含凭据，请勿公开。
- 初装不启动，默认直连。在 **服务 → honk** 确认 LAN 接口和管理地址的直连规则，保留备用管理通道。不要与 dae 或其他接管同一接口的代理同时使用。先手动启动、确认连通性，再决定是否开启自启。
- Doona 初始只监听回环。通过 SSH 本地端口转发访问首次管理员设置，切勿将明文管理接口开放到公网。LuCI 负责启停、配置和日志；修改监听地址需重启服务。
- 排障：`/etc/init.d/honk status`、`logread -e honk`。出现异常执行 `/etc/init.d/honk stop`。UDP 接收跟踪依赖额外内核能力，跟踪不可用与 UDP 转发失败不是同一个结论。卸载前先停服务并备份，勿在卸载钩子中删除用户数据。

## 构建与来源

- 商店和桌面共用 [Honk 文档站的 daeuniverse 图标](https://github.com/daeuniverse/repo-for-linux/blob/b27d2ddaa87b0d73ea1895580e64ac6b2aade69f/docs/public/daeuniverse.png)，从 640×640 等比缩至 192×192，保留透明背景。[上游图形素材](https://github.com/daeuniverse/assets/tree/b704160d3b9f295ec1eac453980aa72433bb3906)的 MIT 许可声明随元包安装到 `/usr/share/licenses/app-meta-honk/logo.txt`。本适配由社区维护。

- [honk v0.1.0-beta.8](https://github.com/daeuniverse/honk/tree/v0.1.0-beta.8)（GPL-3.0-only）：使用[该版本官方发布](https://github.com/daeuniverse/honk/releases/tag/v0.1.0-beta.8)的两种静态 musl full 归档。随包保留核心许可证、Doona 与 Doona Lite 的许可和第三方声明。分发时请依 GPL 同步提供相应版本的完整对应源码、构建材料及许可信息，不能只分发二进制。
- [OpenWrt 配置、procd、LuCI 与翻译](https://github.com/daeuniverse/openwrt-packages/tree/dc6714316c6a56522da8395e6c18e6122541954e) 来自 daeuniverse（GPL-3.0-or-later）。两个补丁分别调整内核检查与安全默认值，以及移除独立 APK 更新入口和跨服务操作。所有下载均由 SDK 在构建时按 SHA-256 验证。
- 按 `syncapps.yaml` 同步运行包和元包。在匹配目标的 25.12 SDK 中准备 LuCI 的 `po2lmo` 主机工具与标准依赖，运行包按普通 OpenWrt 包构建；元包使用 `openwrt-app-meta` 的 `meta.mk`。运行包和元包同步更新版本。商店仅需安装 `app-meta-honk`。
- 若直接测试，将 `honk/` 放入 SDK 的 `package/honk/`，元包放入 `package/meta/applications/app-meta-honk/`，将 `meta.mk` 放入 `package/meta/`。在 SDK 中执行 `make defconfig`，再运行 `make package/honk/compile package/meta/applications/app-meta-honk/compile CONFIG_PACKAGE_honk=m CONFIG_PACKAGE_app-meta-honk=m V=s`。已单独准备依赖和运行环境时可用 `NO_DEPS=1` 仅构建上述两包。解出运行包后用 `sh test-package.sh <解包目录>` 检查。不要用宿主根目录作参数。
