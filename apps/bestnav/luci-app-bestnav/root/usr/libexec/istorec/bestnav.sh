#!/bin/sh
# BestNav 容器控制脚本（iStore 约定路径）
#
#   /usr/libexec/istorec/bestnav.sh <action>
#
# 调用方有三个，务必保持接口稳定：
#   1. /etc/init.d/bestnav          开机 / 手动启停
#   2. app-meta-bestnav/config.sh   iStore 安装完成后的自动配置
#   3. app-meta-bestnav/entry.sh    iStore 列表页的状态查询（status / start / stop）
#
# ★ 为什么用 docker run 而不是 docker compose：
#   OpenWrt 的 docker-compose 是 Python 实现，要拉 python3 + py3-yaml 等一整套依赖，
#   在 128MB~256MB 的路由上是十几 MB 的闪存开销，且常与小容量 overlay 冲突。
#   iStore 官方容器类应用（ubuntu / dpanel / openwebui）全部是 docker run，
#   这里沿用同一范式，包体只有几 KB，零额外依赖。
#
# ★ 容器命名与「不越权删除」：
#   容器名默认 bestnav，可由 uci bestnav.main.name 覆盖。
#   每次创建都打标签 org.bestnav.managed=istore，
#   删除前先校验标签 —— 用户在命令行手工 docker run 出来的同名容器不会被误删。

set -u

CONFIG=bestnav
SECTION=main
LABEL=org.bestnav.managed
LABEL_VALUE=istore

# iStore 容器类应用默认镜像仓库（国内直连腾讯云）；失败时回退 Docker Hub
DEFAULT_REGISTRY=ccr.ccs.tencentyun.com/bestnav
FALLBACK_REGISTRY=winchtester
PROXY_TAG=1.0

log() { echo "[bestnav] $*"; }

cfg() { uci -q get "$CONFIG.$SECTION.$1" 2>/dev/null; }

load_config() {
	PORT=$(cfg port);            PORT=${PORT:-10788}
	DATA_DIR=$(cfg data_dir);    DATA_DIR=${DATA_DIR:-/opt/bestnav}
	IMAGE_TAG=$(cfg image_tag);  IMAGE_TAG=${IMAGE_TAG:-2.6.0}
	REGISTRY=$(cfg registry);    REGISTRY=${REGISTRY:-$DEFAULT_REGISTRY}
	NAME=$(cfg name);            NAME=${NAME:-bestnav}

	# 时区跟随系统，取不到再退回 Asia/Shanghai
	TZ=$(uci -q get system.@system[0].zonename 2>/dev/null | tr ' ' '_')
	TZ=${TZ:-Asia/Shanghai}

	PROXY_NAME="$NAME-socket-proxy"
	NETWORK="$NAME-net"

	IMAGE="$REGISTRY/bestnav:$IMAGE_TAG"
	IMAGE_FB="$FALLBACK_REGISTRY/bestnav:$IMAGE_TAG"
	PROXY_IMAGE="$REGISTRY/socket-proxy:$PROXY_TAG"
	PROXY_IMAGE_FB="$FALLBACK_REGISTRY/bestnav-socket-proxy:$PROXY_TAG"
}

# ── Docker 可用性 ────────────────────────────────────────────────
require_docker() {
	command -v docker >/dev/null 2>&1 || {
		log "未找到 docker 命令，请先在 iStore 安装 Docker"
		return 1
	}
	docker info >/dev/null 2>&1 || {
		log "Docker 守护进程未运行，请先在 iStore 的 Docker 页面启动它"
		return 1
	}
}

# ── 容器身份判定 ─────────────────────────────────────────────────
container_exists() { docker inspect "$1" >/dev/null 2>&1; }

is_ours() {
	[ "$(docker inspect -f "{{index .Config.Labels \"$LABEL\"}}" "$1" 2>/dev/null)" = "$LABEL_VALUE" ]
}

# 只删除本插件创建的容器；同名但非本插件创建的，一律不动
remove_ours() {
	local name="$1"
	container_exists "$name" || return 0
	if is_ours "$name"; then
		docker rm -f "$name" >/dev/null 2>&1
		return 0
	fi
	return 1
}

# 同名容器是否来自本项目的镜像（即用户早期按文档手工 docker compose 部署的那套）
legacy_is_bestnav() {
	local img
	img=$(docker inspect -f '{{.Config.Image}}' "$1" 2>/dev/null)
	case "$img" in
		*/bestnav:*|bestnav:*) return 0 ;;
	esac
	return 1
}

# 旧部署把 /app/data 挂在哪（命名卷或宿主目录都可能）。
# 接管时必须沿用同一个源，否则新实例从空数据启动，用户会以为数据丢了。
legacy_data_source() {
	docker inspect -f \
		'{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Source}}{{end}}{{end}}' \
		"$1" 2>/dev/null
}

# 安装前把名字和端口收回来：
#   - 自己上次建的 → 删掉重建
#   - 旧的 compose 部署（镜像对得上）→ 停掉并改名 <name>-legacy，数据在宿主目录里不受影响
#   - 其它来源的同名容器 → 中止，绝不越权
reclaim_name() {
	local name="$1"

	container_exists "$name" || return 0

	if is_ours "$name"; then
		docker rm -f "$name" >/dev/null 2>&1
		return 0
	fi

	if legacy_is_bestnav "$name"; then
		local legacy="$name-legacy"
		log "检测到旧的 BestNav 容器 $name（非本插件创建），停止并改名为 $legacy 让出端口"
		docker update --restart=no "$name" >/dev/null 2>&1
		docker stop "$name" >/dev/null 2>&1
		container_exists "$legacy" && docker rm -f "$legacy" >/dev/null 2>&1
		docker rename "$name" "$legacy" >/dev/null 2>&1 && return 0
		log "改名失败，已中止"
		return 1
	fi

	log "已存在同名容器 $name 且不是 BestNav，为避免误删已中止。"
	log "请先处理该容器，或在 LuCI 页面把「容器名」改成别的值。"
	return 1
}

# 拉镜像：先主仓库，失败回落备仓库，再退回本地已有镜像
RESOLVED_IMAGE=
resolve_image() {
	local primary="$1" fallback="$2"

	if docker pull "$primary"; then
		RESOLVED_IMAGE="$primary"
		return 0
	fi
	if docker image inspect "$primary" >/dev/null 2>&1; then
		log "无法拉取 $primary，改用本地已有镜像"
		RESOLVED_IMAGE="$primary"
		return 0
	fi
	log "主仓库不可用，回退 $fallback"
	if docker pull "$fallback"; then
		RESOLVED_IMAGE="$fallback"
		return 0
	fi
	if docker image inspect "$fallback" >/dev/null 2>&1; then
		log "无法拉取 $fallback，改用本地已有镜像"
		RESOLVED_IMAGE="$fallback"
		return 0
	fi
	log "两个仓库都无法拉取，请检查网络或稍后重试"
	return 1
}

# ── 设备指纹 ─────────────────────────────────────────────────────
# Pro 授权按容器内 /etc/machine-id 生成设备指纹；OpenWrt 默认没有这个文件，
# 缺失时 docker 会把 bind mount 建成空目录，指纹随之失效 —— 必须提前补上。
ensure_machine_id() {
	# 旧版手工部署时 Docker 可能把缺失的源路径建成了目录；
	# 空目录可以回收，非空目录不能碰，直接告警。
	if [ -d /etc/machine-id ]; then
		rmdir /etc/machine-id 2>/dev/null || {
			log "警告：/etc/machine-id 是非空目录，无法写入 Pro 设备指纹"
			return 1
		}
		log "已移除 /etc/machine-id 空目录（旧部署遗留）"
	fi
	[ -s /etc/machine-id ] && return 0
	local id
	id=$(od -An -tx1 -N16 /dev/urandom 2>/dev/null | tr -d ' \n')
	if [ "${#id}" -lt 32 ]; then
		id=$(date +%s%N 2>/dev/null | md5sum | cut -c1-32)
	fi
	if ! printf '%s\n' "$id" >/etc/machine-id; then
		log "警告：无法写入 /etc/machine-id，Pro 授权可能不可用"
		return 1
	fi
	log "已生成 /etc/machine-id（Pro 授权所需的稳定设备指纹）"
}

ensure_dirs() {
	mkdir -p "$DATA_DIR/data" || return 1
	case "$DATA_DIR" in
		/tmp/*|/overlay/*)
			log "警告：数据目录位于 $DATA_DIR，重启后会丢失，建议改到 /mnt 下的磁盘"
			;;
	esac
	return 0
}

# 镜像以非 root（uid 1000）运行，而宿主上刚 mkdir 出来的目录属 root，
# 容器写 /app/data/.secrets 会 permission denied 直接 panic 重启。
# 用镜像自己的 User 字段来 chown，避免把 uid 写死在未来版本里失效。
# （生产 compose 用的是 docker named volume，Docker 会自动套用镜像目录的属主，所以没踩到。）
chown_data() {
	local path="$1" image="$2" user
	[ -d "$path" ] || return 0
	user=$(docker inspect -f '{{.Config.User}}' "$image" 2>/dev/null)
	[ -n "$user" ] || return 0
	chown -R "$user" "$path" 2>/dev/null || {
		log "警告：无法把 $path 的属主改为 $user，容器可能因无权写入而反复重启"
		return 1
	}
	return 0
}

port_in_use() {
	local p="$1"
	netstat -ltn 2>/dev/null | awk 'NR>2 {print $4}' | grep -q "[:.]$p\$"
}

# ── 主流程 ───────────────────────────────────────────────────────
do_install() {
	require_docker || return 1
	ensure_dirs || return 1
	ensure_machine_id

	# 先收回容器名与端口（重建即升级，数据目录不动）
	# 旧部署存在时先记下它的数据源，接管后沿用，避免"看起来数据丢了"
	LEGACY_DATA=""
	if container_exists "$NAME" && ! is_ours "$NAME"; then
		LEGACY_DATA=$(legacy_data_source "$NAME")
	fi
	reclaim_name "$NAME" || return 1
	reclaim_name "$PROXY_NAME" || return 1

	DATA_MOUNT="$DATA_DIR/data"
	if [ -n "$LEGACY_DATA" ]; then
		DATA_MOUNT="$LEGACY_DATA"
		log "沿用旧部署的数据目录：$DATA_MOUNT"
	fi

	if port_in_use "$PORT"; then
		log "端口 $PORT 已被其它程序占用，请在 LuCI 页面换一个端口后重试"
		return 1
	fi

	resolve_image "$IMAGE" "$IMAGE_FB" || return 1
	local app_image="$RESOLVED_IMAGE"
	local proxy_image=""
	if resolve_image "$PROXY_IMAGE" "$PROXY_IMAGE_FB"; then
		proxy_image="$RESOLVED_IMAGE"
	else
		log "Docker API 代理镜像不可用，跳过代理（仅「Docker 管理」卡片不可用）"
	fi

	chown_data "$DATA_MOUNT" "$app_image"

	# 自定义 bridge 网络：容器之间用名字互相解析，不占用宿主的 2375 端口
	docker network inspect "$NETWORK" >/dev/null 2>&1 ||
		docker network create "$NETWORK" >/dev/null || return 1

	# 1) socket-proxy —— 失败不阻塞主功能（导航本身不需要 Docker 管理）
	if [ -n "$proxy_image" ]; then
		log "启动 Docker API 代理..."
		if ! docker run -d \
			--name "$PROXY_NAME" \
			--label "$LABEL=$LABEL_VALUE" \
			--restart on-failure:3 \
			--network "$NETWORK" \
			--cap-drop ALL \
			-v /var/run/docker.sock:/var/run/docker.sock:ro \
			"$proxy_image" >/dev/null; then
			log "Docker API 代理启动失败，导航主功能不受影响，仅「Docker 管理」卡片不可用"
		fi
	else
		log "跳过 Docker API 代理"
	fi

	# 2) 主应用
	log "启动 BestNav（镜像 $app_image，端口 $PORT）..."
	# 在宿主机侧读取发行标识注入容器（容器内 /etc/openwrt_release 是镜像自身的，不能代表宿主）
	HOST_PLATFORM=istore
	case "$(cat /etc/openwrt_release 2>/dev/null || true)" in
		*istoreos*|*iStoreOS*) HOST_PLATFORM=istore ;;
		*immortalwrt*|*ImmortalWrt*) HOST_PLATFORM=immortalwrt ;;
		*openwrt*|*OpenWrt*) HOST_PLATFORM=openwrt ;;
	esac
	docker run -d \
		--name "$NAME" \
		--label "$LABEL=$LABEL_VALUE" \
		--hostname bestnav \
		--restart unless-stopped \
		--network "$NETWORK" \
		--cap-drop ALL \
		--security-opt no-new-privileges:true \
		-p "$PORT:3000" \
		-v "$DATA_MOUNT:/app/data" \
		-v /etc/machine-id:/etc/machine-id:ro \
		-v /proc:/host-proc:ro \
		-v /sys:/host-disk/sys:ro \
		-e "TZ=$TZ" \
		-e "BESTNAV_HOST_PLATFORM=$HOST_PLATFORM" \
		-e GOMEMLIMIT=100MiB \
		-e GOGC=30 \
		-e "DOCKER_HOST=tcp://$PROXY_NAME:2375" \
		--log-driver json-file \
		--log-opt max-size=10m \
		--log-opt max-file=3 \
		--health-cmd 'curl -fsS http://127.0.0.1:3000/api/health || exit 1' \
		--health-interval 60s \
		--health-timeout 5s \
		--health-retries 3 \
		--health-start-period 10s \
		"$app_image" >/dev/null || {
		log "BestNav 启动失败，执行 docker logs $NAME 查看原因"
		return 1
	}

	# 起完立刻看一眼：崩溃重启的容器同样会被 docker run 判为成功，
	# 不在这里拦住，iStore 会显示「安装成功」而用户打开是 502。
	sleep 3
	local state
	state=$(docker inspect -f '{{.State.Status}}' "$NAME" 2>/dev/null)
	if [ "$state" != "running" ]; then
		log "容器未能保持运行（$state），最后 20 行日志："
		docker logs --tail 20 "$NAME" 2>&1
		return 1
	fi

	log "完成：http://<路由器IP>:$PORT/"
	return 0
}

do_start() {
	require_docker || return 1
	# 还没部署过就交给 install，开机流程不在这里拉镜像
	container_exists "$NAME" || return 0
	docker start "$PROXY_NAME" >/dev/null 2>&1
	docker start "$NAME" >/dev/null 2>&1 || {
		log "启动失败，执行 docker logs $NAME 查看原因"
		return 1
	}
	return 0
}

do_stop() {
	require_docker || return 1
	docker stop "$NAME" >/dev/null 2>&1
	docker stop "$PROXY_NAME" >/dev/null 2>&1
	return 0
}

do_restart() {
	do_stop
	do_start
}

do_rm() {
	require_docker || return 1
	remove_ours "$NAME"
	remove_ours "$PROXY_NAME"
	docker network rm "$NETWORK" >/dev/null 2>&1
	log "容器清理完成（仅删除本插件容器），数据目录 $DATA_DIR 保留"
	return 0
}

do_status() {
	load_config
	container_exists "$NAME" || return 1
	docker inspect -f '{{.State.Status}}' "$NAME" 2>/dev/null
}

do_port() {
	load_config
	container_exists "$NAME" || return 1
	docker port "$NAME" 3000/tcp 2>/dev/null | head -n1 | sed 's/.*://'
}

do_logs() {
	docker logs --tail "${1:-80}" "$NAME" 2>&1
}

usage() {
	cat <<-EOF
		usage: $0 <action>
		  install   拉取镜像并（重）建容器，首次安装也用它
		  upgrade   同 install（显式拉取最新镜像）
		  start     启动已存在的容器
		  stop      停止容器
		  restart   重启容器
		  rm        删除容器（保留数据目录）
		  status    打印容器状态，未部署时无输出
		  port      打印宿主端口
		  logs      打印最近日志
	EOF
}

load_config

ACTION=${1:-}
[ $# -gt 0 ] && shift

case "$ACTION" in
	install | upgrade) do_install ;;
	start)             do_start ;;
	stop)              do_stop ;;
	restart)           do_restart ;;
	rm)                do_rm ;;
	status)            do_status ;;
	port)              do_port ;;
	logs)              do_logs "$@" ;;
	*)                 usage; exit 1 ;;
esac
