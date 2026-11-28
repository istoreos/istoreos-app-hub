# KSpeeder 显式网关配对

客户端默认 `local`，不会通过 LAN DNS 自动发现并切换网关。路由器开启 gateway 不改变 LAN DNS；升级时清理旧版本自动生成的 `/tmp/kspeeder-gateway.hosts` 及其 dnsmasq 注册。

1. 更新到支持认证 v1 的 KSpeeder 服务端与 ks-cli。
2. 通过可信的 HTTPS/SSH 管理连接打开 LuCI，启用“网关模式”，保存并应用。
3. 重载页面查看“网关认证密钥”。密钥为路由器生成的 32 字节随机值，不能用管理员口令替代。
4. 在客户端执行 `ks-cli gateway use gateway --address 路由器IP:端口`，在隐藏输入提示中粘贴密钥。验证失败保留原配置。自动化可传 `--key-file PATH`，不要把密钥写进命令行参数。
5. 使用 `ks-cli gateway status` 检查；`ks-cli gateway use local` 恢复默认本机模式。

密钥保存在 `/etc/kspeeder/gateway.key`，权限 0600，作为 conffile 保留。服务仅在启用 gateway 时获得 `KSPEEDER_GATEWAY_KEY_FILE`。密钥不进入 UCI、不经 KSpeeder 管理 HTTP API 返回。密钥保护所有配对客户端，持有者具有同等权限；泄露后删除密钥文件并重新应用，所有客户端重新配对。停用模式不会删除密钥，重新启用可继续使用。

认证采用 TLS 1.3，客户端与服务端从随机密钥派生不同角色的 Ed25519 身份，并在每次连接验证对端公钥。控制请求和下载数据使用同一认证隧道；不依赖公开下载的 linkease.net 证书私钥。原生工具的内层 HTTPS 校验仍保留。

## 发布顺序

本次 runtime release 为 3、LuCI 为 0.9.1-r4、meta release 为 14。runtime 与 ks-cli 配方当前仍引用已发布的 0.9.1 二进制。正式发布认证功能时，必须先发布包含本次服务端和 CLI 的新二进制，再更新两个配方的版本及 SHA256；不能沿用旧包哈希假定功能已上线。

启动脚本先调用 `iStoreEnhance --gateway-auth-version`，只有输出 `1` 才启用 gateway；旧二进制拒绝启动该模式，不会用共享证书假冒认证成功。默认关闭 gateway 时不会增加能力探测进程。

Docker daemon 的解析和证书信任独立于客户端，具体支持边界见 CLI 的网关文档，不能用一次客户端 DNS 检查作为数据身份保证。

## 验证

运行 `python3 apps/istoreenhance/tests/test_gateway_auth.py` 和 `python3 apps/istoreenhance/tests/test_istoreenhance_package_contract.py`。同时检查 init 的 `sh -n`、CBI 的 `luac -p` 和 gettext 的 `msgfmt --check`。本次不发布包、不修改在线路由器。
