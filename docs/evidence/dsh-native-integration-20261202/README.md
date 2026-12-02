# DSH Native M4 验收

结果：第三轮通过。M1–M4 状态见 [里程碑计划](../../plans/dsh-native-milestones.json)，机器可读结果见 [summary.json](summary.json)。

目标是完成 Standard Native 的安装、管理和实际使用，同时保留已有 Standard / Browser Enhanced Docker。复杂的独立 Browser Worker 继续延期。

任务树：

1. 管理：LuCI 运行方式、存储和安装来源；状态与桌面入口；Native 回滚按钮。
2. 迁移与切换：新安装默认 Native；旧 Docker 配置保留；独立应用数据、共享工作目录；失败恢复与并发互斥。
3. 包验收：候选 IPK 安装、真实版本升级、卸载和重装；保留用户数据与共享 SDK；源码与安装内容核对。
4. 功能验收：真实浏览器登录、模型写读文件、终端输入与尺寸变化、重启和回滚；已有 Docker 两种模式回归。

| 验收目标 | ARM 实机 | x86 KVM |
| --- | --- | --- |
| 网关认证、Host/Origin/CSRF、资源、WebSocket、凭证保护 | 33 项通过 | 33 项通过 |
| LuCI 字段、认证入口、桌面注册、密钥不回显 | 8 项通过 | 8 项通过 |
| 非 root、原生模块、SQLite、PTY、完整 bubblewrap 沙箱 | 12 项通过 | 12 项通过 |
| 依赖闭包与版本约束 | 158 个包 / 46 项约束 | 158 个包 / 46 项约束 |
| 新旧配置迁移与元数据默认路径 | 6 项通过 | 6 项通过 |
| 双向切换、失败恢复、中断子进程清理、互斥、重启 | 7 项通过 | 7 项通过 |
| 数据目录隔离、物理别名重叠、无效待应用配置恢复 | 3 项通过 | 3 项通过 |
| 外部工作目录的程序 / 数据回滚 | CLI 与真实 LuCI 按钮通过 | CLI 与真实 LuCI 按钮通过 |
| 浏览器中真实模型写读文件、终端输入与窗口调整 | 通过 | 通过 |
| Standard Docker 登录、资源、WebSocket、桌面入口 | 通过 | 通过 |
| Browser Enhanced 的认证、noVNC、WebSocket、CDP、真实 Chromium 页面 | 通过 | 通过 |
| Browser Enhanced 停止后重新启动并刷新网关 | 通过 | 通过 |
| 真实 opkg 版本升级及卸载 / 重装数据保留 | 通过 | 通过 |
| 最终候选包与源码、维护脚本、安装文件核对 | 24 / 2 / 23 项通过 | 24 / 2 / 23 项通过 |

本地 17 项契约检查、Shell/Lua/Node 语法检查及 `git diff --check` 通过。M3 已完成两种原始实机的生命周期、离线重启、真实重启与模型工具测试；M4 另完成 x86 虚拟机的真实重启自启动测试。

第三轮补齐了三处实际集成问题：回滚按钮触发配置应用以进入任务队列；应用进程显式使用 `/bin/sh`，避免继承服务账户的 `/bin/false`；Browser Enhanced 刷新网关时直接检查核心容器状态，以支持网关停止后的恢复。

最终候选包保存在仓库的 `tmp/dsh-native-final-r3/`，摘要和 SHA256 见 [candidate-artifacts.json](candidate-artifacts.json)。运行包为 `dsh 0.2.1-4`，LuCI 为 `1.1.0-1`，元数据为 `1.0.0-6`，Native 核心为 DSH `0.2.2-rc.5`。版本升级使用明确标记的合成前置控制版本 `0.2.1-3`，不声称它是历史 Native 发布包。

这些 IPK 根据所属安装配方和原始维护脚本构建，用于设备验收；未执行正式 SDK/APK 构建、软件源发布或 Git 推送。

环境边界见 [test-environments.json](test-environments.json)：原始 x86 `.244` 在 M4 中失联，`.7` 同样不可达，原因未确认。本轮最终 x86 验收使用独立的 4 GiB iStoreOS KVM 环境；M3 的 2 GiB x86 实机结果仍保留。不能把本轮结果表述为原始失联设备或此前低内存问题已经修复。

临时模型凭证已移除，扫描无残留，原模型提供方配置未修改。测试服务已停止并禁用，独立虚拟机已关机；卸载保留的数据、工作目录、共享 SDK 和候选包均保留。原始 x86 中断产生的空捕获文件不是通过证据。x86 卸载检查的测试绑定文件名修正及续验记录见 [amd64-vm-uninstall.json](amd64-vm-uninstall.json)。
