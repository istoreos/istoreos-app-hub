#!/bin/sh
set -eu
runtime=/usr/libexec/istorec/octop.sh
case "${1:-}" in
	status)
		state="$($runtime status)" || exit 1
		deployed=0; running=0
		[ "$state" = uninstalled ] || deployed=1
		[ "$state" != running ] || running=1
		. /usr/share/libubox/jshn.sh
		json_init
		json_add_string app octop
		json_add_boolean docker 1
		json_add_boolean deployed "$deployed"
		json_add_boolean running "$running"
		json_add_string href /cgi-bin/luci/admin/services/octop
		if [ "$running" = 1 ]; then
			json_add_string web '/cgi-bin/luci/admin/services/linkease_apps/open?id=octop'
		fi
		json_dump
		json_cleanup >/dev/null
		;;
	start|stop) exec "$runtime" "$1" ;;
	*) printf 'Unknown action\n' >&2; exit 1 ;;
esac
