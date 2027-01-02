#!/bin/sh
# iStore 安装 / 卸载时自动执行（META_AUTOCONF 里的 path + enable）
#
# iStore 会注入这几个环境变量：
#   ISTORE_CONF_DIR    用户在安装时选定的数据盘目录（path 选项）
#   ISTORE_DONT_START  非空表示安装后不立即启动
#
# ★ 数据目录强制落到 ISTORE_CONF_DIR：默认的 /opt/bestnav 在 overlay 上，
#   导航数据 + 日志会持续增长，小闪存路由必被撑爆。

[ -z "$ISTORE_CONF_DIR" ] && exit 1

uci -q batch <<-EOF >/dev/null || exit 1
	set bestnav.main.data_dir="$ISTORE_CONF_DIR/BestNav"
	commit bestnav
EOF

ISTORE_ACTION=install
[ -z "$ISTORE_DONT_START" ] || ISTORE_ACTION=stop

/usr/libexec/istorec/bestnav.sh "$ISTORE_ACTION" || [ "$ISTORE_ACTION" = stop ]
