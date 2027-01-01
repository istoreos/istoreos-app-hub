#!/bin/sh
# PS5 Blu-Point OpenWrt 守护进程（安全优化版）
# 单实例锁 + 冷却退避 + 连续失败熔断；默认不自动回退其它固件版本
IFACE="${PS5BLU_IFACE:-br-lan}"
FW="${PS5BLU_FW:-13.60}"
TARGET="${PS5BLU_TARGET:-10.77.0.2}"
IP="${PS5BLU_IP:-10.77.0.1}"
PAYLOAD="${PS5BLU_PAYLOAD:-relapse}"
AUTOLOAD="${PS5BLU_AUTOLOAD:-/usr/libexec/ps5blu/payloads/pldmgr_v0.6.6.elf}"
COOLDOWN=300
MAXFAIL=2
DIR=/usr/libexec/ps5blu
LOG=/tmp/ps5blu.log
LOCK=/var/run/ps5blu.lock
FUSED=/var/run/ps5blu.fused
DONE=/var/run/ps5blu.done
PUSHFAIL=/var/run/ps5blu.pushfail

log() { echo "[$(date '+%F %T')] $*" >> $LOG; logger -t ps5blu "$*"; }

# 单实例锁
if ! mkdir "$LOCK" 2>/dev/null; then log "已有实例在运行，退出"; exit 0; fi
# 退出时只释放锁；10.77.0.1/24 保留，方便事后连 PS5:9021/8888 或手动补推（手动停止服务时由 init 的 stop_service 移除）
cleanup() { rmdir "$LOCK" 2>/dev/null; }
trap cleanup EXIT INT TERM

# 等接口出现
n=0
while ! ip link show dev "$IFACE" >/dev/null 2>&1; do
	n=$((n+1)); [ $n -gt 60 ] && { log "接口 $IFACE 不存在，退出"; exit 1; }; sleep 1
done
# 熔断标记：连续失败后需手动删除 /var/run/ps5blu.fused 或重启服务才会恢复
if [ -f "$FUSED" ]; then log "检测到熔断标记 $FUSED，不自动重试"; exit 0; fi
updateblock_redirect() {
  [ "$(uci -q get ps5blu.main.block_updates)" = "1" ] || return 0
  [ -x "$DIR/ps5blu-updateblock.sh" ] && "$DIR/ps5blu-updateblock.sh" "$1" >> $LOG 2>&1
}
if [ -f "$DONE" ]; then log "检测到已完成标记 $DONE（已越狱成功），不重复注入；删除该文件或重启服务可再次执行"; exit 0; fi
updateblock_redirect redirect-off  # 开机/登录阶段先不重定向 DNS，越狱成功后才挡更新

ip addr show dev "$IFACE" | grep -q " $IP/" || ip addr add "$IP/24" dev "$IFACE" 2>/dev/null
[ -f "$LOG" ] && [ "$(wc -c < $LOG)" -gt 1048576 ] && mv "$LOG" "$LOG.1"
log "PS5 Blu-Point 启动(安全模式)：iface=$IFACE fw=$FW target=$TARGET payload=$PAYLOAD cooldown=${COOLDOWN}s maxfail=$MAXFAIL"

fails=0
while :; do
	log "尝试固件 $FW（连续失败 $fails/$MAXFAIL）…"
	_start=$(wc -l < $LOG)
	python3 -u "$DIR/exploit.py" --iface "$IFACE" --target-ip "$TARGET" --firmware "$FW" --payload "$PAYLOAD" --ra-interval 1 -v >> $LOG 2>&1
	rc=$?
	log "固件 $FW 结束 rc=$rc"
	if tail -n +$((_start+1)) "$LOG" | grep -q "RELAPSE: DONE"; then
		log "越狱成功（日志出现 RELAPSE: DONE）"
		if [ -f "$AUTOLOAD" ]; then
			log "自动加载：推送 $AUTOLOAD → ${TARGET}:9021（最多等约 50 秒，9021 可能稍后才监听）"
			rm -f "$PUSHFAIL"
			python3 -u "$DIR/ps5blu-push.py" "$TARGET" 9021 "$AUTOLOAD" 35 >> $LOG 2>&1
			if tail -n 3 "$LOG" | grep -q "PUSH_OK"; then
				log "自动加载：payload 已送达 elfldr 9021（pldmgr 将按已保存的自动加载列表加载插件）"
			else
				touch "$PUSHFAIL"
				log "自动加载：推送失败（9021 一直未就绪）；已写 $PUSHFAIL 并保留 $IP/24，可稍后手动补推：python3 $DIR/ps5blu-push.py $TARGET 9021 $AUTOLOAD 35"
			fi
		else
			log "自动加载：未找到 $AUTOLOAD，跳过推送"
		fi
		touch "$DONE"
		updateblock_redirect redirect-on  # 越狱成功后只对已越狱 PS5 开启更新阻断
		log "本轮越狱流程完成，写 $DONE；守护进程保持待命，等待 PS5 重启/离线后自动重新武装"
		# PS5 是否还有越狱端口存活（elfldr 9021 / pldmgr 8084 / ROP 9020 任一开着即认为仍处于越狱态）
		port_alive() {
			python3 - "$TARGET" <<'PYEOF'
import socket, sys
host = sys.argv[1]
for port in (9021, 8084, 9020):
    s = socket.socket(); s.settimeout(0.4)
    try:
        if s.connect_ex((host, port)) == 0:
            sys.exit(0)
    finally:
        s.close()
sys.exit(1)
PYEOF
		}
		off=0
		deadports=0
		seen_reboot=0
		while [ -f "$DONE" ]; do
			if ping -c 1 -W 1 "$TARGET" >/dev/null 2>&1; then
				off=0
				# 休眠安全：只有先观察到 PS5 真实掉线（连续离线≥3次约6秒）后重新上线，端口探测才生效；
				# 单纯在线但端口全关（进入休眠/网络待机，ping 仍通）不重新武装，避免攻击休眠机
				if [ "$seen_reboot" = "1" ]; then
					if port_alive; then deadports=0; else deadports=$((deadports+1)); fi
					[ $deadports -ge 5 ] && { log "检测到 PS5 掉线重连后越狱端口全关约10秒，判定已重启未越狱"; break; }
				else
					deadports=0
				fi
			else
				off=$((off+1))
				[ $off -ge 3 ] && seen_reboot=1
			fi
			[ $off -ge 15 ] && break  # 连续离线约30秒也算重启
			sleep 2
		done
		updateblock_redirect redirect-off  # PS5 离线/重启：撤掉重定向，下次开机登录不卡
		rm -f "$DONE" "$PUSHFAIL"
		log "检测到 PS5 已离线/重启，自动重新武装：等待 PS5 重新上线…"
		while ! ping -c 1 -W 1 "$TARGET" >/dev/null 2>&1; do sleep 2; done
		log "PS5 已重新上线，开始新一轮自动越狱（发 RA 触发 Solicit）"
		fails=0
		continue
	fi
	fails=$((fails+1))
	if [ $fails -ge $MAXFAIL ]; then
		touch "$FUSED"
		log "连续失败 $fails 次，熔断：停止重试并退出（删除 $FUSED 或重启服务可恢复）"
		exit 0
	fi
	log "失败，冷却 ${COOLDOWN}s 后再试一次"
	sleep $COOLDOWN
done
