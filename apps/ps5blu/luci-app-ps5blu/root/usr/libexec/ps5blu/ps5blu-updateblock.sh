#!/bin/sh
# PS5 更新阻断 v3（定向 + 防火墙 IP 集拒绝）：
# - 独立 procd dnsmasq（/etc/ps5blu-dnsblock.conf，10.77.0.1:5353）不做 NXDOMAIN/NULL 拦截，正常返回真实 IP（登录/插件下载快）
# - 对 15 个索尼更新域名（系统更新检查/下载 + 游戏更新 CDN；不含登录账号域名）用 dnsmasq nftset 把解析出的 IP 加入 nft 集合 inet ps5blu_update v4/v6
# - nft filter（仅已越狱 target_ip 的流量）对这些 IP 的 TCP 80/443 回 RST、其余回 ICMP port-unreachable（快速失败）
# - nft ps5dns 仅把 target_ip 的 DNS 重定向到独立实例（其它设备/未越狱 PS5 直接走主 DNS，完全不受影响）
# - 两个 nft 表写入 /usr/share/nftables.d/ruleset-pre 持久化；CordCloud/OpenClash 覆写 dhcp/重启主 dnsmasq 不影响独立实例
ACTION="${1:-apply}"
TARGET=$(uci -q get ps5blu.main.target_ip); [ -n "$TARGET" ] || TARGET=10.77.0.2
HOST=$(uci -q get ps5blu.main.host_ip); [ -n "$HOST" ] || HOST=10.77.0.1
CONF=/etc/ps5blu-dnsblock.conf
INIT=/etc/init.d/ps5blu-dnsblock
DNS_NFT=/usr/share/nftables.d/ruleset-pre/22-ps5-dns.nft
IP_NFT=/usr/share/nftables.d/ruleset-pre/23-ps5-update-ipblock.nft
LIST="ps5.update.playstation.net update.playstation.net update2.playstation.net update3.playstation.net update4.playstation.net update.net.playstation.net al02.cdn.update.playstation.net gst.prod.dl.playstation.net gs2.ww.prod.dl.playstation.net gs2.prod.dl.playstation.net sgst.prod.dl.playstation.net oss.dl.playstation.net gs.ww.np.dl.playstation.net b0.ww.np.dl.playstation.net psn-rsc.prod.dl.playstation.net"
clean_legacy() {
  for e in $(uci -q show dhcp.@dnsmasq[0].address 2>/dev/null | sed -n "s/.*address='\([^']*\)'.*/\1/p"); do
    case "$e" in */#|/ps5.update.playstation.net/|/update.playstation.net/|/gst.prod.dl.playstation.net/) uci -q del_list dhcp.@dnsmasq[0].address="$e";; esac
  done
  uci -q delete dhcp.ps5blu_dns 2>/dev/null
  uci commit dhcp 2>/dev/null
}
case "$ACTION" in
  apply)
    clean_legacy
    /etc/init.d/dnsmasq restart >/dev/null 2>&1
    {
      echo "port=5353"
      echo "listen-address=$HOST"
      echo "bind-dynamic"
      echo "no-resolv"
      echo "no-hosts"
      echo "no-poll"
      echo "user=dnsmasq"
      echo "group=dnsmasq"
      echo "server=127.0.0.1#53"
      for d in $LIST; do
        echo "nftset=/$d/4#inet#ps5blu_update#v4"
        echo "nftset=/$d/6#inet#ps5blu_update#v6"
      done
    } > "$CONF"
    mkdir -p /usr/share/nftables.d/ruleset-pre
    cat > "$DNS_NFT" <<EOF
table inet ps5dns {
	chain prerouting {
		type nat hook prerouting priority -110; policy accept;
		ip saddr $TARGET udp dport 53 counter dnat ip to $HOST:5353 comment "ps5blu: only jailed PS5 DNS -> update-block instance"
		ip saddr $TARGET tcp dport 53 counter dnat ip to $HOST:5353 comment "ps5blu: only jailed PS5 DNS TCP -> update-block instance"
	}
}
EOF
    cat > "$IP_NFT" <<EOF
table inet ps5blu_update {
	set v4 { type ipv4_addr; flags timeout; }
	set v6 { type ipv6_addr; flags timeout; }
	chain filter {
		type filter hook prerouting priority -310; policy accept;
		iifname "br-lan" ip saddr $TARGET ip daddr @v4 tcp dport { 80, 443 } counter reject with tcp reset comment "ps5blu: reject jailed PS5 update CDN TCP"
		iifname "br-lan" ip saddr $TARGET ip daddr @v4 counter reject with icmp port-unreachable comment "ps5blu: reject jailed PS5 update CDN IPv4"
		iifname "br-lan" ip6 daddr @v6 tcp dport { 80, 443 } counter reject with tcp reset comment "ps5blu: reject jailed PS5 update CDN TCP6"
		iifname "br-lan" ip6 daddr @v6 counter reject with icmpv6 port-unreachable comment "ps5blu: reject jailed PS5 update CDN IPv6"
	}
}
EOF
    nft delete table inet ps5dns 2>/dev/null
    nft delete table inet ps5blu_update 2>/dev/null
    fw4 restart >/dev/null 2>&1
    [ -x "$INIT" ] && { "$INIT" enable; "$INIT" restart; }
    echo "updateblock: v3 applied (DNS real IP via ${HOST}:5353; target=$TARGET connections to update CDN IPs rejected by nft)"
    ;;
  remove)
    [ -x "$INIT" ] && { "$INIT" stop >/dev/null 2>&1; "$INIT" disable >/dev/null 2>&1; }
    rm -f "$CONF" "$DNS_NFT" "$IP_NFT"
    nft delete table inet ps5dns 2>/dev/null
    nft delete table inet ps5blu_update 2>/dev/null
    clean_legacy
    /etc/init.d/dnsmasq restart >/dev/null 2>&1
    fw4 restart >/dev/null 2>&1
    echo "updateblock: v3 removed"
    ;;
  redirect-on|redirect-off)
    # v3: nft 重定向/IP集合常驻（由 ruleset-pre 持久化），这两个动作保留为兼容 daemon 旧 hook，不做任何改动
    echo "updateblock: v3 always-on (no-op $ACTION)"
    ;;
  status)
    n=$(grep -c '^nftset=.*#v4' "$CONF" 2>/dev/null)
    v4=$(nft list set inet ps5blu_update v4 2>/dev/null | grep -c 'elements')
    echo "updateblock: v3 domains=$n/15 target=$TARGET listen=${HOST}:5353 pid=$(pgrep -f 'dnsmasq -C /etc/ps5blu-dnsblock.conf' | head -1) redirect_rules=$(nft list table inet ps5dns 2>/dev/null | grep -c redirect) update_ipv4_elements=$v4"
    ;;
  *) echo "usage: $0 apply|remove|status"; exit 1;;
esac