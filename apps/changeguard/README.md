# changeguard

ChangeGuard 是 KAIPlus 的独立保护守护程序，仅提供本机 root 专用 Unix socket 和 CLI。
软件中心入口和通知由 app-meta-kaiplus 承担，不增加独立 GUI、登录或 HTTP 监听。

0.3.6-1 固定运行 /usr/sbin/changeguard_bin。控制配置在 /etc/changeguard/config.json，
控制状态在该目录的本地子目录；KAI Home 登记不迁移目录、不要求守护退出。
旧 recoveryConfig 布局由独立 migrate-control 兼容转换，源材料和备份数据保留。

init 不解析配置、不执行初始化、维护或同步恢复。stop/restart 不依赖备份磁盘。
升级前按 procd PID 有限等待旧进程；postinst 独立尝试初始化、一次性旧布局转换和启用/
重启，任何维护错误均不阻断包事务。配置损坏或旧盘缺失时后台提供禁写诊断状态。

Linkspace 0.3.3-4 移除所有 ChangeGuard 生命周期钩子。普通任务验证已安装后端的包身份；
恢复任务只用自己的冻结程序。KAI init 不检查或启动 ChangeGuard。KAIPlus 1.0.26-2
及 app-meta-kaiplus 1.0.26-2 同步通知和依赖下限。

ChangeGuard 启动失败或 Linkspace 不可用（包括两者同时故障），均不得阻止 KAIPlus
启动。KAIPlus 保留正常页面和未启用保护的会话，保护功能单独报告不可用。

/usr/libexec/changeguard-config-repair 仅用于显式救援，与市场的同名脚本保持逐字节一致。
市场提供独立修复按钮及 .run 上传包，普通应用安装不依赖修复成功。旧脚本在解包前
失败的设备仍可通过 .run 先修复已知废弃 http 字段；未知字段和损坏 JSON 不会被清空。

源码/候选文件部署不等于正式 IPK/APK 已发布。发布前必须生成匹配的运行时归档并核对
release.mk，分别验证 iStoreOS24/opkg 与25/apk。
