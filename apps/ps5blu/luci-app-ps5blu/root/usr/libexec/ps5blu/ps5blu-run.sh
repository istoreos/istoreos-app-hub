#!/bin/sh
# 运行 /var/run 下的副本：opkg 升级覆盖原脚本时，正在跑的 ash 不会因文件被替换而读到 EOF 退出
cp /usr/libexec/ps5blu/ps5blu-daemon.sh /var/run/ps5blu-daemon.run.sh
chmod +x /var/run/ps5blu-daemon.run.sh
exec /bin/sh /var/run/ps5blu-daemon.run.sh
