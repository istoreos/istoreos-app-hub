#!/bin/sh
# iStore 应用列表页的状态入口（本文件存在即自动获得 entrysh 标记）
#
# 只读：绝不在查询状态时安装或创建容器，否则打开商店首页就会触发拉镜像。

ISTOREC_SCRIPT=/usr/libexec/istorec/bestnav.sh

[ -x "$ISTOREC_SCRIPT" ] || exit 1

read_state() {
	state=$("$ISTOREC_SCRIPT" status 2>/dev/null) || return 1
	case "$state" in
		''|running|created|restarting|paused|exited|dead|removing) ;;
		*) return 1 ;;
	esac
}

status() {
	local host="${1:-127.0.0.1}" port running=0 deployed=0

	read_state || return 1
	[ -z "$state" ] || deployed=1

	if [ "$state" = running ]; then
		running=1
		port=$("$ISTOREC_SCRIPT" port 2>/dev/null)
		if [ -n "$port" ]; then
			case "$port" in *[!0-9]*) return 1 ;; esac
			if [ "${#port}" -gt 5 ] || [ "$port" -lt 1 ] || [ "$port" -gt 65535 ]; then
				return 1
			fi
		fi
	fi

	. /usr/share/libubox/jshn.sh
	json_init
	json_add_string app bestnav
	json_add_boolean docker 1
	json_add_boolean running "$running"
	json_add_boolean deployed "$deployed"
	if [ "$running" = 1 ] && [ -n "$port" ]; then
		json_add_string web ":$port"
		json_add_string href "http://$host:$port/"
		json_add_string protocol http
		json_add_string port "$port"
	fi
	json_dump
	json_cleanup >/dev/null
}

start() {
	read_state || return 1
	[ -n "$state" ] || return 1
	[ "$state" != running ] || return 0
	"$ISTOREC_SCRIPT" start
}

stop() {
	read_state || return 1
	[ "$state" = running ] || return 0
	"$ISTOREC_SCRIPT" stop
}

action="${1:-}"
[ "$#" -eq 0 ] || shift

case "$action" in
	status|start|stop) "$action" "$@" ;;
	*) echo 'Unknown action' >&2; exit 1 ;;
esac
