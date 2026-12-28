#!/bin/sh
# Lucky STUN 助手 - 卸载脚本
# 用法: uninstall.sh [--keep|--purge]
#   --keep   仅卸载程序，保留 /etc/stunlink 数据（默认）
#   --purge  卸载程序并删除 /etc/stunlink 数据
# 环境变量 STUNLINK_UNINSTALL_DELAY 可延迟执行秒数（Web 内触发时用于先返回响应）

MODE="${1:---keep}"
case "$MODE" in
	--keep|--purge) ;;
	*)
		echo "用法: $0 [--keep|--purge]" >&2
		exit 2
		;;
esac

# 先把自己复制到 /tmp 再执行：安装包被删除后脚本自身也可能一起消失
SELF="$0"
case "$SELF" in
	/tmp/stunlink-uninstall.sh) ;;
	*)
		if [ -f "$SELF" ] && cp -f "$SELF" /tmp/stunlink-uninstall.sh 2>/dev/null; then
			chmod 755 /tmp/stunlink-uninstall.sh 2>/dev/null
			STUNLINK_UNINSTALL_DELAY="${STUNLINK_UNINSTALL_DELAY:-0}" \
				exec /bin/sh /tmp/stunlink-uninstall.sh "$MODE"
		fi
		;;
esac

DELAY="${STUNLINK_UNINSTALL_DELAY:-0}"
case "$DELAY" in
	''|*[!0-9]*) DELAY=0 ;;
esac
[ "$DELAY" -gt 0 ] && sleep "$DELAY"

# 停止服务并取消开机自启
if [ -x /etc/init.d/stunlink ]; then
	/etc/init.d/stunlink stop >/dev/null 2>&1
	/etc/init.d/stunlink disable >/dev/null 2>&1
fi

# 先移除元数据包，再移除主包；不存在的包跳过
if command -v apk >/dev/null 2>&1; then
	apk info -e app-meta-stunlink >/dev/null 2>&1 && apk del app-meta-stunlink >/dev/null 2>&1
	apk info -e luci-app-stunlink >/dev/null 2>&1 && apk del luci-app-stunlink >/dev/null 2>&1
elif command -v opkg >/dev/null 2>&1; then
	opkg list-installed 2>/dev/null | grep -q '^app-meta-stunlink ' && opkg remove app-meta-stunlink >/dev/null 2>&1
	opkg list-installed 2>/dev/null | grep -q '^luci-app-stunlink ' && opkg remove luci-app-stunlink >/dev/null 2>&1
fi

# 仅在 --purge 时清除数据，路径写死并做存在性检查
if [ "$MODE" = "--purge" ] && [ -d /etc/stunlink ]; then
	rm -rf /etc/stunlink
fi

# 清理 LuCI 缓存，保证菜单项立即消失
rm -f /tmp/luci-indexcache /tmp/luci-indexcache.* 2>/dev/null
rm -rf /tmp/luci-modulecache 2>/dev/null

# 自身副本与临时标记
rm -f /tmp/stunlink-uninstall.sh 2>/dev/null

exit 0
