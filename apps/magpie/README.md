# magpie for iStoreOS

把 [yetone/magpie](https://github.com/yetone/magpie) 的官方 Linux 终端版（`magpie-cli-linux-<arch>`，MIT）
重新打包成 iStoreOS 的 `.ipk`（24.10，opkg）和 `.apk`（25.12，apk）。**一个包装完**：magpie 服务、procd
启动脚本和 LuCI 页面都在同一个 `magpie` 包里；没有改官方二进制。

- 上游：`v0.1.7217`
- 包：`magpie` 0.1.7217-2（ipk `0.1.7217-2` / apk `0.1.7217-r2`）

## 目录

```text
apps/magpie/
├── magpie/            # 运行包：官方二进制 + init + config + LuCI 页面（luasrc/、root/）
└── app-meta-magpie/   # 软件中心元数据
```

`luci-app-magpie` 不再是单独的包：页面文件就在 `magpie/luasrc/` 与 `magpie/root/` 里，
`magpie/Makefile` 的 install 段把它们装到 `/usr/lib/lua/luci/...` 和 `/usr/share/rpcd/acl.d/`。
（这来自 iStoreOS 24.10 的单包提交 istoreos/istore-repo#902 与 openwrt-app-meta#784。）

## 说明

- `magpie/Makefile`：`PKG_SOURCE` 直接取官方 release 的 `magpie-cli-linux-<arch>`（x86_64 → amd64，
  aarch64 → arm64），`PKG_HASH` 是官方 `SHA256SUMS` 的 sha256，不编译源码。
- `magpie/files/`：`etc/init.d/magpie`（procd）、`etc/config/magpie`（UCI）、
  `usr/libexec/magpie/musl-alias.sh`、`usr/bin/magpie-web-url`、`usr/share/magpie/{README.md,LICENSE}`。
- LuCI 页面六页 + 控制台链接：概览 / 网关 / 供应商 / 路由分组 / 用量 / 服务设置 / 控制台。
- `app-meta-magpie/`：iStore 元数据，`META_DEPENDS:=+magpie`，`META_LUCI_ENTRY:=/cgi-bin/luci/admin/services/magpie`。

## Bun 与 mise 运行时

插件宿主在 Bun 上跑。以前 magpie 会自己把 Bun 下载到 `/etc/magpie/config/magpie/runtimes/bun/…`
（在系统分区）。按 jannson 的建议，改成用 iStoreOS 的 mise 运行时：在 `/mnt` 的运行时仓库里
`mise-istore use -g bun@1.5.0` 装一份 Bun，`etc/init.d/magpie` 启动时用 `mise-istore which bun`
找到它，然后 export `MAGPIE_BUN` 给 magpie（magpie 认这个环境变量，见 `internal/plugin/bun.go`），
这样 magpie 就不用自己再下一份到系统盘。

```sh
# 管理员在路由器上装一次（会落在 mise 的 runtime_dir，即 /mnt 的运行时仓库里）：
mise-istore use -g bun@1.5.0
/etc/init.d/magpie restart
```

说明：mise-runtime（`luci-app-mise` 那套受控 catalog）现在的 `catalog.json` 只有
node / python / rust / go / java / zig，`contract.lua` 的 tools 也是白名单、artifact 只收
tar.gz/tar.xz/tar.zst/deb（Bun 官方包是 zip）。所以在 mise-runtime 支持 bun 之前，我们走的是
上面这条：jdx `mise` 本体（`mise-istore`）来装 bun；`luci-app-mise` 的 mise-runtime 还没动。
等 mise-runtime 加了 bun 条目后，可以改成 `dependency-client.ensure(root, <bun entry id>)` 的正式实例。
