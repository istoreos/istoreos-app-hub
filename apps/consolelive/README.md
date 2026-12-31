# ConsoleLive

[上游源码](https://github.com/arjenzhou/luci-app-consolelive) · [安装与配置](https://github.com/arjenzhou/luci-app-consolelive#快速开始) · [项目主页](https://arjenzhou.com/consolelive/)

ConsoleLive 在路由器上接收 PS5 原生播送或局域网 RTMP 输入。可在局域网观看，向已获授权的目标转推，或在手机、电脑和电视上查看本场弹幕。仅在局域网观看无需绑定直播平台账号。

## 安装与使用

适用于使用 APK 包管理器且能从软件源获取依赖的 iStoreOS。在软件中心安装后，打开「服务 → ConsoleLive」。直播接收和看板默认关闭。请先确认发送设备、观看范围和内容授权，再启用对应功能。平台推流与弹幕权限分别由平台授予。PS5 仅用于说明兼容性，本项目与索尼集团及 Sony Interactive Entertainment 无隶属或合作关系。

## 维护

- `luci-app-consolelive/` 包含 LuCI 页面和路由器服务，同时生成简体中文语言包。
- `app-meta-consolelive/` 提供软件中心描述和图标，打开按钮指向 LuCI 入口。

应用源码由上游的 [iStore 导出工具](https://github.com/arjenzhou/luci-app-consolelive/blob/main/scripts/istore-sync.uc) 生成。更新时核对[分发说明](https://github.com/arjenzhou/luci-app-consolelive/blob/main/docs/translations.md#导出到-istore)，重新导出包目录，再运行应用目录生成和同步预演。

源码采用 [Apache-2.0](LICENSE)。Unicode 数据许可见[随包声明](luci-app-consolelive/root/usr/share/ucode/consolelive/unicode.txt)。
