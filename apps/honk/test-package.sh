#!/bin/sh
# Run on the files extracted from a built honk APK, not on the live router.
set -eu
root=${1:?usage: check.sh /path/to/extracted-honk}
[ "$root" != / ] && [ -d "$root" ] || exit 1
for name in usr/bin/honk-core etc/init.d/honk usr/share/honk/honk-plugin.json etc/honk/config.dae etc/config/honk usr/lib/lua/luci/i18n/honk.zh-cn.lmo www/luci-static/resources/view/honk/main.js; do
    [ -s "$root/$name" ] || { echo "missing: $name"; exit 1; }
done
[ -x "$root/usr/bin/honk-core" ] && [ -x "$root/etc/init.d/honk" ] || exit 1
sh -n "$root/etc/init.d/honk"
grep -Fq "listen: '127.0.0.1:9527'" "$root/etc/honk/config.dae"
grep -Fq 'fallback: direct' "$root/etc/honk/config.dae"
grep -Fq "option enabled '0'" "$root/etc/config/honk"
[ ! -e "$root/usr/libexec/daeuniverse-pkg" ]
[ "$(readlink "$root/usr/share/linkease/apps.d/30-honk.json")" = /usr/share/honk/honk-plugin.json ]
[ -s "$root/usr/share/licenses/honk/doona/NOTICE" ]
[ -s "$root/usr/share/licenses/honk/doona-lite/NOTICE" ]
echo 'OK: runtime files, loopback, direct routing, disabled boot, registration and notices'
