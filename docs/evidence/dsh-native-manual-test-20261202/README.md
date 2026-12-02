# DSH Native 人工验收环境

Standard Native 的 M1–M4 开发与自动验收已完成。功能提交：`62daf7c3a01215e1afdd2e86f56e25ee0c753894`。本环境已部署并保持运行，等待用户人工确认；复杂的独立 Browser Worker 继续延期。

后续人工验收发现的登录 403 已修复，运行包升级到 `0.2.1-5`。当前地址、数据与用户设置的密钥不变；修复及回归记录见 [登录修复验收](../dsh-native-login-fix-20261202/README.md)。本目录最初的 `deployment.json` 是首次部署时的历史快照。

- 测试机：`192.168.30.93`，ARM64 实机。
- DSH：[http://192.168.30.93:13080/](http://192.168.30.93:13080/)
- LuCI：[DSH 管理页](http://192.168.30.93/cgi-bin/luci/admin/services/dsh)
- 运行方式：Standard Native，使用已校验 OCI 依赖；本次没有执行 `npm ci`。
- 服务：健康、非 root，已设置开机自启。
- 数据目录：`/mnt/nvme0n1-1/Configs/DSH-Native-ManualTest-20261202`
- 工作目录：`/mnt/nvme0n1-1/Configs/DSH-Workspace-ManualTest-20261202`

Native 登录页填写管理员密钥，不需要用户名。密钥沿用测试机现有配置；通过已授权 SSH 读取：

```sh
ssh root@192.168.30.93 'cat /etc/dsh/admin.key'
```

模型 API Key 与上述登录密钥不同。本环境使用独立的新数据目录，没有预填模型凭证。首次进入后在 DSH 中配置模型提供方，选择上面的工作目录，即可测试模型会话、文件读写与终端。

建议人工检查：

1. 从直接地址及 LuCI 桌面入口登录，确认页面和会话正常打开。
2. 配置模型，让模型创建并读回工作目录中的测试文件；打开终端检查该文件。
3. 通过 LuCI 重启，确认会话及工作文件保留。
4. 如需测试回滚，先执行一次“升级/应用”生成上一版本及快照，再修改测试文件并执行 Native 回滚，确认程序和数据一起恢复。

部署后已通过 33 项网关检查、8 项 LuCI 检查、安装包与源码核对、完整依赖审计，并确认核心和网关均以 UID 999 运行。详情见 [deployment.json](deployment.json)。

本次使用已验收的候选 IPK，尚未做正式 SDK/APK 或软件源发布。测试机其他应用未停止或重新配置；此前验收数据保留在原目录，部署前的 DSH 配置备份位于 `/etc/dsh/manual-test-20261202.pre-deploy.uci`。
