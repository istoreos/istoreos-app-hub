# 可信局域网网关与一次配对

仅用于可信家庭／办公局域网，不建议在公网开启 gateway，不要把网关或管理端口映射到公网。默认 gateway_mode=0。

开启后保存应用：生成并保留 /etc/kspeeder/gateway.key（0600、conffile），在 LuCI 管理页显示/隐藏与复制；密钥不进入 UCI 或 KSpeeder 管理 API。OpenWrt 优先用 hexdump 生成随机密钥，旧二进制不支持 --gateway-auth-version=1 时拒绝开启。

客户端执行 ks-cli gateway use gateway --address 路由器IP:管理端口（默认 5003） 并输入一次同样密钥。控制端口先返回 HTTPS 业务端口，然后在同一 IP 的 HTTPS 端口验证密钥；所有网关域名的本机 DNS 也须匹配该 IP 才保存。支持 --key KEY、--key-file 或隐藏提示；HTTP 不传明文密钥。客户端只保存控制和 HTTPS 业务两个固定地址，不保存密钥；业务不走认证隧道。IP/端口变化重新配对，错误密钥不覆盖旧配置。密钥用于配对，不是所有 LAN 请求的访问控制，更换密钥不会撤销已完成的配对。

网关开关恢复原有 DNS 行为：从 gateway-domains.conf 仅读取 gateway 项映射到 LAN IPv4，幂等注册专属 hosts 文件；关闭、停止或禁用服务时清理文件和注册，不改其他 DNS 条目。旧 Docker relay 别名已不再发布；JSON 的 loopback 字段保留为空数组。KSpeeder 网页继续提供原 hosts/dnsmasq/OpenWrt 配置生成器。

客户端仅在本次业务的所有网关 DNS 结果匹配配对 IP 时直连，不匹配就停止，无 relay 兜底；DNS 必须可信稳定。客户端无需运行本机 KSpeeder。此模式不防恶意 LAN 中的地址冒用、DNS 检查与使用之间的变化或跨网络相同 IP 的替换。

服务端仅在显式启用网关时允许 RFC1918/ULA 的真实连接来源直连下载路由；默认仍只允许 localhost，公网来源及伪造 X-Forwarded-For 不会被放行。Docker registry 的原有访问策略保持不变，公网警告不能替代路由器防火墙。

密钥准备或 DNS 应用失败时仅关闭 gateway，保留本机服务，清理专属 DNS 并记录日志；不覆盖已有坏密钥。服务端启动时只校验一次密钥，TLS 配对、控制 API enabled 和 LAN ACL 共用结果，出错时三者关闭。LuCI 状态轮询读取实际控制 API，自动重启后网关无效也会显示提示；轮询不进入业务数据路径。更换/修复密钥后需重启服务重新读取。

升级顺序：先安装具备控制端口发现及配对能力的 KSpeeder/ks-cli 与其同版本域名清单，再安装配套 LuCI 包，最后显式启用网关并在客户端配对。本次 istoreenhance release 由 3 增为 4、LuCI 由 0.9.1-r4 增为 0.9.1-r5，app-meta-istoreenhance release 由 14 增为 15，仅提示更新，不触发自动配对。
