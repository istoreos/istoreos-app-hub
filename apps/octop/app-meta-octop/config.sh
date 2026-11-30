#!/bin/sh
set -eu
[ -n "${ISTORE_CONF_DIR:-}" ] && [ -n "${ISTORE_PUBLIC_DIR:-}" ] || exit 1
for directory in "$ISTORE_CONF_DIR" "$ISTORE_PUBLIC_DIR"; do
	case "$directory" in /mnt/*) ;; *) exit 1 ;; esac
	case "$directory" in *[!A-Za-z0-9_./-]*|*/../*|*/..|*/./*|*/.) exit 1 ;; esac
done
enabled=1
[ -z "${ISTORE_DONT_START:-}" ] || enabled=0
uci -q set "octop.main.data_path=$ISTORE_CONF_DIR/Octop"
uci -q set "octop.main.workspace_path=$ISTORE_PUBLIC_DIR/Octop"
uci -q set "octop.main.enabled=$enabled"
uci -q commit octop
if [ "$enabled" = 1 ]; then
	/usr/libexec/istorec/octop.sh install
else
	/usr/libexec/istorec/octop.sh stop
fi
