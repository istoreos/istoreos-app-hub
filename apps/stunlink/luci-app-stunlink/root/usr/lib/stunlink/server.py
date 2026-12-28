#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lucky STUN 助手 - 飞牛 fnOS 应用后端
纯标准库实现，无第三方依赖。

功能：
  * 应用级解锁密码（PBKDF2-SHA256），解锁后才可访问数据接口
  * Lucky 后台账号密码加密存储（HMAC-SHA256-CTR + HMAC 校验）
  * 调用 Lucky 接口读取 STUN 穿透结果，并按模板组合访问域名
"""

import argparse
import base64
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

# ---- OpenWrt 兼容：python3-light 缺少 unicodedata，str 主机名会在 idna 编码处失败 ----
try:  # pragma: no cover
    import unicodedata  # noqa: F401
    _HAS_UNICODEDATA = True
except Exception:  # pragma: no cover
    _HAS_UNICODEDATA = False

if not _HAS_UNICODEDATA:  # pragma: no cover
    _RAW_GETADDRINFO = socket.getaddrinfo

    def _compat_getaddrinfo(host, *args, **kwargs):
        if isinstance(host, str):
            try:
                host = host.encode("ascii")
            except UnicodeEncodeError:
                pass
        return _RAW_GETADDRINFO(host, *args, **kwargs)

    socket.getaddrinfo = _compat_getaddrinfo

    _RAW_ENCODE_HOSTNAME = getattr(ssl, "_encode_hostname", None)
    if _RAW_ENCODE_HOSTNAME is not None:
        def _compat_encode_hostname(hostname):
            if isinstance(hostname, str):
                try:
                    hostname = hostname.encode("ascii")
                except UnicodeEncodeError:
                    pass
            return _RAW_ENCODE_HOSTNAME(hostname)

        ssl._encode_hostname = _compat_encode_hostname
    else:
        _RAW_WRAP_SOCKET = ssl.SSLContext.wrap_socket

        def _compat_wrap_socket(self, sock, server_side=False, do_handshake_on_connect=True,
                                suppress_ragged_eofs=True, server_hostname=None, session=None):
            if isinstance(server_hostname, str):
                try:
                    server_hostname = server_hostname.encode("ascii")
                except UnicodeEncodeError:
                    pass
            return _RAW_WRAP_SOCKET(self, sock, server_side, do_handshake_on_connect,
                                    suppress_ragged_eofs, server_hostname, session)

        ssl.SSLContext.wrap_socket = _compat_wrap_socket
# ---- 兼容补丁结束 ----


APP_NAME = "Lucky STUN 助手"
APP_VERSION = "1.4.19"
DEFAULT_PORT = 18080

DATA_DIR = os.environ.get("TRIM_PKGVAR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "var")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

GEO_MMDB_URL = "https://github.com/ljxi/GeoCN/releases/latest/download/GeoCN.mmdb"
GEO_PROVINCE_URL = "https://ipv4.netart.cn/"
GEO_IPDB_REMARK = "geocn"
GEO_IPDB_FILE = "@IPDB/GeoCN.mmdb"
GEO_CRON_NAME = "geocn地址库自动更新"
LAN_WHITELIST_REMARK = "局域网放行"
WAF_INSTANCE_NAME = "大羊推荐"
WHITELIST_BACKUP_PREFIX = "白名单全局设置前备份"
RECYCLE_RETENTION_DAYS = 30
UNINSTALL_SCRIPT = "/usr/lib/stunlink/uninstall.sh"
UNINSTALL_PACKAGE = "luci-app-stunlink"
# 220 字节的最小 GeoCN 格式 mmdb 空库：仅用于在 Lucky 中先注册地址库实例，
# 随后由 Lucky 自己从 GitHub 下载完整库并覆盖该文件，避免经本应用中转 9MB 上传。
GEO_BOOT_MMDB = base64.b64decode(
    "AAABAAABAAAAAAAAAAAAAAAAAAAAAKvN701heE1pbmQuY29t6Upub2RlX2NvdW50wQFLcmVjb3JkX3NpemWhGEppcF92"
    "ZXJzaW9uoQZNZGF0YWJhc2VfdHlwZUVHZW9DTklsYW5ndWFnZXMBBEV6aC1DTltiaW5hcnlfZm9ybWF0X21ham9y"
    "X3ZlcnNpb26hAltiaW5hcnlfZm9ybWF0X21pbm9yX3ZlcnNpb26gS2Rlc2NyaXB0aW9u4UV6aC1DTkhHZW9JUCBk"
    "YktidWlsZF9lcG9jaAQCayjZiQ=="
)

LOG_LOCK = threading.Lock()
# 复用 Lucky 管理员令牌，避免每次读接口都重新登录、把用户正在使用的后台挤下线。
LUCKY_TOKEN_CACHE = {}
LUCKY_TOKEN_LOCK = threading.RLock()


# --------------------------------------------------------------------------
# 日志
# --------------------------------------------------------------------------
def log(msg):
    try:
        with LOG_LOCK:
            path = os.path.join(DATA_DIR, "app.log")
            with open(path, "a", encoding="utf-8") as f:
                f.write("%s - %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
            # 保持日志不超过 512KB
            if os.path.getsize(path) > 512 * 1024:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()[-800:]
                with open(path, "w", encoding="utf-8") as f:
                    f.writelines(lines)
    except Exception:
        pass




# --------------------------------------------------------------------------
# 应用内卸载（仅 OpenWrt 包）
# --------------------------------------------------------------------------
def uninstall_supported():
    """仅 OpenWrt 包内置卸载脚本；飞牛 fpk 由应用中心卸载。"""
    return os.path.isfile(UNINSTALL_SCRIPT) and os.path.isdir("/etc/init.d")


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def start_uninstall(purge):
    """延迟 2 秒后台执行卸载，先让 HTTP 响应返回。"""
    if not uninstall_supported():
        raise RuntimeError("当前环境不支持应用内卸载，请在应用中心卸载")
    env = dict(os.environ)
    env["STUNLINK_UNINSTALL_DELAY"] = "2"
    args = ["/bin/sh", UNINSTALL_SCRIPT, "--purge" if purge else "--keep"]
    subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
        cwd="/",
        env=env,
    )

# --------------------------------------------------------------------------
# 本地加密工具
# --------------------------------------------------------------------------
def derive_key(secret, label=b"stunlink-vault-v1"):
    return hashlib.sha256(secret + label).digest()


def _keystream(key, nonce, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def vault_encrypt(key, plain: str) -> str:
    """HMAC-SHA256 计数模式流加密 + HMAC 完整性校验。"""
    data = plain.encode("utf-8")
    nonce = secrets.token_bytes(16)
    ct = bytes(a ^ b for a, b in zip(data, _keystream(key, nonce, len(data))))
    tag = hmac.new(key, b"auth" + nonce + ct, hashlib.sha256).digest()[:16]
    return base64.b64encode(nonce + ct + tag).decode()


def vault_decrypt(key, blob: str) -> str:
    raw = base64.b64decode(blob.encode())
    nonce, ct, tag = raw[:16], raw[16:-16], raw[-16:]
    expect = hmac.new(key, b"auth" + nonce + ct, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(tag, expect):
        raise ValueError("vault integrity check failed")
    data = bytes(a ^ b for a, b in zip(ct, _keystream(key, nonce, len(ct))))
    return data.decode("utf-8")


def hash_password(password: str, salt: bytes = None, iterations: int = 200000) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256$%d$%s$%s" % (
        iterations,
        base64.b64encode(salt).decode(),
        base64.b64encode(dk).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iters))
        return hmac.compare_digest(base64.b64encode(dk).decode(), hash_b64)
    except Exception:
        return False


# --------------------------------------------------------------------------
# RSA 公钥加密（PKCS#1 v1.5），用于 Lucky 3.x 的加密登录
# --------------------------------------------------------------------------
class _DerReader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def read_tlv(self):
        if self.pos + 2 > len(self.data):
            raise ValueError("der truncated")
        tag = self.data[self.pos]
        self.pos += 1
        length = self.data[self.pos]
        self.pos += 1
        if length & 0x80:
            nbytes = length & 0x7F
            length = int.from_bytes(self.data[self.pos:self.pos + nbytes], "big")
            self.pos += nbytes
        value = self.data[self.pos:self.pos + length]
        self.pos += length
        return tag, value


def parse_rsa_public_key(pem: str):
    body = "".join(line.strip() for line in pem.strip().splitlines() if "-----" not in line)
    der = base64.b64decode(body)
    r = _DerReader(der)
    tag, seq = r.read_tlv()  # SubjectPublicKeyInfo
    r2 = _DerReader(seq)
    tag, alg = r2.read_tlv()
    tag, bitstr = r2.read_tlv()
    if not bitstr:
        raise ValueError("empty bit string")
    inner = bitstr[1:] if bitstr[0] == 0 else bitstr
    r3 = _DerReader(inner)
    tag, rsaseq = r3.read_tlv()
    r4 = _DerReader(rsaseq)
    tag, n_bytes = r4.read_tlv()
    tag, e_bytes = r4.read_tlv()
    return int.from_bytes(n_bytes, "big"), int.from_bytes(e_bytes, "big")


def rsa_pkcs1_encrypt(pem: str, message: bytes) -> bytes:
    n, e = parse_rsa_public_key(pem)
    k = (n.bit_length() + 7) // 8
    if len(message) > k - 11:
        raise ValueError("message too long for rsa key")
    ps_len = k - len(message) - 3
    padding = bytearray()
    while len(padding) < ps_len:
        chunk = secrets.token_bytes(ps_len - len(padding))
        padding.extend(b for b in chunk if b != 0)
    em = b"\x00\x02" + bytes(padding[:ps_len]) + b"\x00" + message
    c = pow(int.from_bytes(em, "big"), e, n)
    return c.to_bytes(k, "big")


# --------------------------------------------------------------------------
# Lucky 客户端
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# GeoCN 地址库 / 省级地区
# --------------------------------------------------------------------------
def mask_ip(value):
    """展示用脱敏：IPv4 保留前两段，IPv6 保留前两组。"""
    text = str(value or "").strip().strip("[]")
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return "***"
    if ip.version == 4:
        parts = text.split(".")
        return ".".join(parts[:2] + ["*", "*"]) if len(parts) == 4 else "***"
    parts = text.split(":")
    return ":".join(parts[:2] + ["*"] * max(0, 8 - len(parts[:2]))) if parts else "***"


def _walk_ip_strings(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, str) and re.search(r"(?i)ipv4|ipv6|addr|address|ip", str(key)):
                yield value
            else:
                for item in _walk_ip_strings(value):
                    yield item
    elif isinstance(obj, list):
        for value in obj:
            for item in _walk_ip_strings(value):
                yield item
    elif isinstance(obj, str):
        yield obj


def ddns_current_ips(client):
    """从 Lucky「动态域名 - 任务记录」读取当前解析的 IPv4 / IPv6。"""
    try:
        tasks = client.ddns_tasklist()
    except Exception:
        return "", ""
    v4, v6 = [], []
    for text in _walk_ip_strings(tasks):
        for token in re.findall(r"[0-9a-fA-F:.]+", text):
            token = token.strip(".")
            if not token or (":" not in token and "." not in token):
                continue
            try:
                ip = ipaddress.ip_address(token)
            except ValueError:
                continue
            if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
                continue
            if ip.version == 4:
                if token not in v4:
                    v4.append(token)
            elif token not in v6:
                v6.append(token)

    def pick(items):
        for ip in items:
            if ipaddress.ip_address(ip).is_global:
                return ip
        return items[0] if items else ""

    return pick(v4), pick(v6)


def local_ipv4_netmasks():
    """本机 IPv4 -> 前缀长度映射，用于与 Lucky 同机时按真实掩码换算网段。"""
    masks = {}
    try:
        import subprocess
        out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True,
                             text=True, timeout=3).stdout
        for line in out.splitlines():
            match = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/(\d+)", line)
            if match:
                masks[match.group(1)] = int(match.group(2))
    except Exception:
        pass
    return masks


LAN_IFACE_SKIP = ("lo", "docker", "veth", "virbr", "tailscale", "zt", "tun",
                  "tap", "wg", "kube", "cni", "flannel", "ifb", "dummy")
LAN_IFACE_WAN_PREFIX = ("ppp", "wan", "wwan", "rmnet", "usb", "cell", "lte", "5g")
LAN_ADDR_KEYS = ("AddressList", "Addresses", "AddrList", "IPv4List", "IPv4",
                 "IPList", "Addr", "NetAddrList")
LAN_NAME_KEYS = ("NetInterfaceName", "InterfaceName", "IfaceName", "IfName", "Name")


def _walk_json(node, depth=0):
    """递归遍历 JSON，产出所有 dict 节点。"""
    if depth > 8:
        return
    if isinstance(node, dict):
        yield node
        for value in node.values():
            for item in _walk_json(value, depth + 1):
                yield item
    elif isinstance(node, list):
        for value in node:
            for item in _walk_json(value, depth + 1):
                yield item


def _iface_name(entry):
    for key in LAN_NAME_KEYS:
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _iface_addr_tokens(entry):
    tokens = []
    for key in LAN_ADDR_KEYS:
        value = entry.get(key)
        if isinstance(value, str):
            tokens.append(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, (str, int, float)):
                    tokens.append(str(item))
    return tokens


def _scan_ipv4_tokens(node, depth=0):
    """兜底：从任意层级字符串中提取 IPv4（可带前缀）。"""
    found = []
    if depth > 8:
        return found
    if isinstance(node, str):
        found.extend(re.findall(r"\d{1,3}(?:\.\d{1,3}){3}(?:/(?:\d{1,2}|\d{1,3}(?:\.\d{1,3}){3}))?", node))
    elif isinstance(node, dict):
        for value in node.values():
            found.extend(_scan_ipv4_tokens(value, depth + 1))
    elif isinstance(node, list):
        for value in node:
            found.extend(_scan_ipv4_tokens(value, depth + 1))
    return found


def _parse_ipv4_interface(token, masks):
    text = str(token or "").strip()
    match = re.match(r"^(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}|\d{1,3}(?:\.\d{1,3}){3}))?$", text)
    if not match:
        return None
    ip_text, mask = match.group(1), match.group(2)
    if mask is not None and "." in mask:
        try:
            mask = str(bin(int(ipaddress.IPv4Address(mask))).count("1"))
        except ValueError:
            return None
    if mask is None:
        mask = str(masks.get(ip_text, 24))
    try:
        return ipaddress.ip_interface("%s/%s" % (ip_text, mask))
    except ValueError:
        return None


def _usable_ipv4(iface):
    ip = iface.ip
    return (ip.version == 4 and not ip.is_loopback and not ip.is_link_local
            and not ip.is_multicast and not ip.is_unspecified)


def lucky_lan_networks(client, diag=None):
    """读取 Lucky 所在主机的局域网 IPv4 网段，如 192.168.1.213 换算为 192.168.1.0/24。

    兼容不同版本 netinterfaces 字段差异：优先按网卡名过滤虚拟网卡并取私网地址，
    取不到时退回「非公网地址」，最后兜底扫描整个响应中的 IPv4 字符串。
    """
    resp = client.netinterfaces()
    masks = local_ipv4_netmasks()
    preferred, fallback, seen_names = [], [], []
    sources = {}
    for node in _walk_json(resp):
        name = _iface_name(node)
        tokens = _iface_addr_tokens(node)
        if not name or not tokens:
            continue
        if name not in seen_names:
            seen_names.append(name)
        low = name.lower()
        if low.startswith(LAN_IFACE_SKIP):
            continue
        is_wan = low.startswith(LAN_IFACE_WAN_PREFIX)
        for token in tokens:
            iface = _parse_ipv4_interface(token, masks)
            if iface is None or not _usable_ipv4(iface):
                continue
            network = str(iface.network)
            ip = iface.ip
            source_names = sources.setdefault(network, [])
            if name not in source_names:
                source_names.append(name)
            if ip.is_private and not is_wan:
                if network not in preferred:
                    preferred.append(network)
            elif not is_wan and (ip.is_private or not ip.is_global) and network not in fallback:
                fallback.append(network)
    networks = preferred
    if not networks:
        for token in _scan_ipv4_tokens(resp):
            iface = _parse_ipv4_interface(token, masks)
            if iface is None or not _usable_ipv4(iface):
                continue
            network = str(iface.network)
            ip = iface.ip
            if (ip.is_private or not ip.is_global) and network not in networks:
                networks.append(network)
    if not networks:
        networks = fallback
    if diag is not None:
        diag["interfaces"] = seen_names[:12]
        diag["sources"] = {key: value[:4] for key, value in sources.items()}
    return networks


LAN_IFACE_VIRTUAL_PREFIX = ("docker", "br-", "veth", "virbr", "cni", "flannel",
                            "kube", "podman", "lxc", "lxd", "incus", "vnet")


def lan_network_details(client, diag=None):
    """返回可供前端勾选的局域网网段：[{"cidr": "192.168.1.0/24", "interfaces": [...], "virtual": False}]"""
    diag = diag if diag is not None else {}
    nets = lucky_lan_networks(client, diag)
    sources = diag.get("sources") or {}
    items = []
    for net in nets:
        names = sources.get(net) or []
        virtual = any(str(name).lower().startswith(LAN_IFACE_VIRTUAL_PREFIX) for name in names)
        items.append({"cidr": net, "interfaces": names[:3], "virtual": virtual})
    return items


def normalize_lan_networks(values):
    """校验并规范化前端勾选的局域网网段，返回去重后的 CIDR 列表。"""
    out = []
    for raw in (values or []):
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            net = ipaddress.ip_network(text, strict=False)
        except ValueError:
            raise LuckyError("局域网网段格式不正确：%s" % text, "param")
        if net.version != 4:
            raise LuckyError("局域网放行仅支持 IPv4 网段：%s" % text, "param")
        cidr = str(net)
        if cidr not in out:
            out.append(cidr)
    if len(out) > 32:
        raise LuckyError("勾选的局域网网段过多（%d 个），请精简后重试" % len(out), "param")
    return out


def _size_to_bytes(text):
    match = re.match(r"\s*([0-9.]+)\s*([KMGT]?i?B)", str(text or ""), re.I)
    if not match:
        return 0
    value = float(match.group(1))
    unit = match.group(2).upper().replace("I", "")
    power = {"B": 0, "KB": 1, "MB": 2, "GB": 3, "TB": 4}.get(unit, 0)
    return int(value * (1024 ** power))


def wait_ipdb_downloaded(client, key, timeout=240):
    """等待 Lucky 完成地址库下载，返回 (是否成功, 大小文本)。"""
    deadline = time.time() + timeout
    last_size = ""
    while time.time() < deadline:
        try:
            item = next((x for x in client.ipdb_items()
                         if str(x.get("Key") or "") == str(key)), None)
        except Exception:
            item = None
        if item:
            last_size = str(item.get("Size") or "")
            if _size_to_bytes(last_size) >= 1024 * 1024:
                return True, last_size
        time.sleep(2)
    return False, last_size


def normalize_province(name):
    name = re.sub(r"\s+", "", str(name or ""))
    for suffix in ("壮族自治区", "回族自治区", "维吾尔自治区", "特别行政区", "自治区", "省", "市"):
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def fetch_public_province():
    """通过 ipv4.netart.cn 读取当前出口 IP 的省级地区（短名，如「省级」）。"""
    req = urllib.request.Request(
        GEO_PROVINCE_URL,
        headers={"User-Agent": "StunLink/" + APP_VERSION, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise LuckyError("读取省级地区失败：%s" % exc, "network")
    if not isinstance(data, dict):
        raise LuckyError("省级地区接口返回格式不正确", "format")
    short = (((data.get("geo_cn") or {}).get("division") or {}).get("short") or [])
    raw = short[0] if short else (data.get("subdivision") or "")
    province = normalize_province(raw)
    if not province:
        raise LuckyError("省级地区接口未返回省份信息", "format")
    return province, data.get("ip") or "", data.get("city") or ""


class LuckyError(Exception):
    def __init__(self, message, kind="error"):
        super().__init__(message)
        self.kind = kind


class LuckyClient:
    def __init__(self, base_url, account, password, skip_tls_verify=True, timeout=12):
        base = (base_url or "").strip().rstrip("/")
        if not base:
            raise LuckyError("未填写 Lucky 访问地址", "config")
        if not re.match(r"^https?://", base, re.I):
            base = "http://" + base
        self.base = base
        self.account = account or ""
        self.password = password or ""
        self.skip_tls_verify = bool(skip_tls_verify)
        self.timeout = timeout
        self.token = None
        self.legacy = False
        self._ctx = None
        self._cache_key = (
            self.base,
            self.account,
            hashlib.sha256(self.password.encode("utf-8")).hexdigest(),
        )
        with LUCKY_TOKEN_LOCK:
            self.token = LUCKY_TOKEN_CACHE.get(self._cache_key)

    def _remember_token(self, token):
        if not token:
            return
        with LUCKY_TOKEN_LOCK:
            LUCKY_TOKEN_CACHE[self._cache_key] = token

    def _forget_token(self):
        with LUCKY_TOKEN_LOCK:
            LUCKY_TOKEN_CACHE.pop(self._cache_key, None)

    # -- HTTP -------------------------------------------------------------
    def _ssl_context(self):
        if self._ctx is None:
            ctx = ssl.create_default_context()
            if self.skip_tls_verify:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            self._ctx = ctx
        return self._ctx

    def _request(self, path, method="GET", payload=None, headers=None, timeout=None):
        url = self.base + path
        data = None
        hdrs = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            kwargs = {"timeout": timeout or self.timeout}
            if url.lower().startswith("https"):
                kwargs["context"] = self._ssl_context()
            with urllib.request.urlopen(req, **kwargs) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read()
            try:
                return exc.code, json.loads(body.decode("utf-8"))
            except Exception:
                if exc.code in (401, 403, 404):
                    raise LuckyError(
                        "Lucky 返回状态码 %s。请确认后台地址与端口是否正确；"
                        "若 Lucky 开启了安全入口（安全码），需要把安全码路径一起填上，"
                        "例如 http://192.168.1.2:5425/mycode 中的 /mycode 就是安全码" % exc.code, "http")
                raise LuckyError("Lucky 返回异常状态码 %s" % exc.code, "http")
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise LuckyError("无法连接 Lucky（%s）：%s" % (self.base, reason), "network")
        except socket.timeout:
            raise LuckyError("连接 Lucky 超时（%s）" % self.base, "network")
        try:
            return 200, json.loads(body.decode("utf-8"))
        except Exception:
            raise LuckyError(
                "Lucky 返回的不是有效 JSON。请确认地址是 Lucky 后台地址；"
                "若 Lucky 开启了安全入口（安全码），需要把安全码路径一起填上，"
                "例如 http://192.168.1.2:5425/mycode 中的 /mycode 就是安全码", "http")

    # -- 登录 -------------------------------------------------------------
    def login(self):
        with LUCKY_TOKEN_LOCK:
            cached = LUCKY_TOKEN_CACHE.get(self._cache_key)
        if cached:
            self.token = cached
            return
        if not self.account or not self.password:
            raise LuckyError("未配置 Lucky 账号或密码", "config")
        try:
            self._login_v3()
            self.legacy = False
            return
        except LuckyError as exc:
            if exc.kind in ("network",):
                raise
            # 返回内容不是 JSON（例如地址错、缺安全码、返回的是网页）时，
            # 旧版登录同样不会成功，直接把可读提示返回给用户。
            if "不是有效 JSON" in str(exc):
                raise LuckyError(str(exc), "auth")
            v3_msg = str(exc)
        # 兼容旧版 Lucky（明文登录接口）
        try:
            self._login_legacy()
            self.legacy = True
            return
        except LuckyError as exc:
            if exc.kind == "network":
                raise
            raise LuckyError(
                "Lucky 登录失败：%s / 旧版登录：%s。请确认账号密码与后台版本。" % (v3_msg, str(exc)),
                "auth",
            )

    def _login_v3(self):
        session = secrets.token_hex(32)
        status, ch = self._request(
            "/api/login/challenge", headers={"Lucky-Login-Session": session}
        )
        if not isinstance(ch, dict) or ch.get("ret") != 0:
            msg = (ch or {}).get("msg") if isinstance(ch, dict) else None
            raise LuckyError(msg or "获取登录挑战失败（非 Lucky 3.x 或地址不正确）", "challenge")
        plain = json.dumps(
            {
                "account": self.account,
                "password": self.password,
                "twoFA": "",
                "challengeId": ch.get("challengeId", ""),
                "nonce": ch.get("nonce", ""),
            },
            separators=(",", ":"),
        )
        cipher = base64.b64encode(rsa_pkcs1_encrypt(ch["publicKey"], plain.encode("utf-8"))).decode()
        status, resp = self._request(
            "/api/login",
            method="POST",
            payload={"challengeId": ch.get("challengeId", ""), "cipherText": cipher},
            headers={"Lucky-Login-Session": session},
        )
        if not isinstance(resp, dict) or resp.get("ret") != 0:
            msg = (resp or {}).get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "账号或密码错误", "auth")
        token = resp.get("token")
        if not token:
            raise LuckyError("登录成功但未返回令牌", "auth")
        self.token = token
        self._remember_token(token)

    def _login_legacy(self):
        payload_variants = [
            {"username": self.account, "password": self.password},
            {"account": self.account, "password": self.password},
        ]
        last_msg = "无响应"
        for payload in payload_variants:
            status, resp = self._request("/api/login", method="POST", payload=payload)
            if isinstance(resp, dict) and resp.get("ret") == 0:
                self.token = resp.get("token")
                if self.token:
                    self._remember_token(self.token)
                    return
            if isinstance(resp, dict):
                last_msg = resp.get("msg") or last_msg
        raise LuckyError(last_msg, "auth")

    # -- 业务 -------------------------------------------------------------
    def _authed_get(self, path):
        if not self.token:
            self.login()
        status, resp = self._request(
            path, headers={"Lucky-Admin-Token": self.token}
        )
        if isinstance(resp, dict) and resp.get("ret") == -1:
            self.token = None
            self._forget_token()
            self.login()
            status, resp = self._request(
                path, headers={"Lucky-Admin-Token": self.token}
            )
        return resp

    def stun_rules(self):
        resp = self._authed_get("/api/stunrulelist")
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的 STUN 数据格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取 STUN 规则失败", "api")
        rules = resp.get("list") or []
        stats = resp.get("statistics") or {}
        return bool(resp.get("ModuleEnable", True)), rules, stats

    def web_rules(self):
        """读取 Web 服务规则（Lucky 3.x）。旧版本无此模块时抛 unsupported。"""
        try:
            resp = self._authed_get("/api/webservice/rules?includeWorkspace=true")
        except LuckyError as exc:
            if exc.kind in ("http", "format"):
                raise LuckyError(
                    "当前 Lucky 版本不支持 Web 服务规则接口（需要 3.0 及以上）", "unsupported"
                )
            raise
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的 Web 服务数据格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取 Web 服务规则失败", "api")
        return resp.get("ruleList") or []

    def web_rule_detail(self, key):
        """读取单条 Web 服务规则，返回完整可回写结构。"""
        resp = self._authed_get("/api/webservice/rule/" + urllib.parse.quote(str(key)))
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的 Web 服务规则格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取 Web 服务规则详情失败", "api")
        rule = resp.get("rule")
        if not isinstance(rule, dict):
            raise LuckyError("Web 服务规则详情为空", "format")
        return rule

    def web_rule_save(self, rule):
        """保存 Web 服务规则（PUT /api/webservice/rule/{RuleKey}）。"""
        key = str((rule or {}).get("RuleKey") or "").strip()
        if not key:
            raise LuckyError("Web 服务规则缺少 RuleKey，无法保存", "format")
        status, resp = self._authed_request(
            "/api/webservice/rule/" + urllib.parse.quote(key), method="PUT", payload=rule
        )
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的保存结果格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "保存 Web 服务规则失败", "api")
        return resp

    def ddns_tasklist(self):
        """读取「动态域名」任务及其记录，用于取 IPv4 · 默认线路的域名。"""
        try:
            resp = self._authed_get("/api/ddnstasklist")
        except LuckyError as exc:
            if exc.kind in ("http", "format"):
                raise LuckyError(
                    "当前 Lucky 版本不支持动态域名任务接口（需要 3.0 及以上）", "unsupported"
                )
            raise
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的动态域名数据格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取动态域名任务失败", "api")
        return resp

    def _authed_request(self, path, method="GET", payload=None, timeout=None):
        if not self.token:
            self.login()
        status, resp = self._request(
            path, method=method, payload=payload,
            headers={"Lucky-Admin-Token": self.token}, timeout=timeout
        )
        if isinstance(resp, dict) and resp.get("ret") == -1:
            self.token = None
            self._forget_token()
            self.login()
            status, resp = self._request(
                path, method=method, payload=payload,
                headers={"Lucky-Admin-Token": self.token}, timeout=timeout
            )
        return status, resp

    def _authed_raw(self, path):
        """下载型接口（如配置备份），返回 (文件名, 内容字节)。"""
        if not self.token:
            self.login()
        url = self.base + path
        req = urllib.request.Request(url, headers={"Lucky-Admin-Token": self.token})
        kwargs = {"timeout": max(self.timeout, 60)}
        if url.lower().startswith("https"):
            kwargs["context"] = self._ssl_context()
        try:
            with urllib.request.urlopen(req, **kwargs) as resp:
                body = resp.read()
                disposition = resp.headers.get("Content-Disposition") or ""
        except urllib.error.HTTPError as exc:
            raise LuckyError("Lucky 备份配置接口返回状态码 %s" % exc.code, "http")
        except urllib.error.URLError as exc:
            raise LuckyError("连接 Lucky 备份接口失败：%s" % getattr(exc, "reason", exc), "network")
        name = ""
        m = re.search(r'filename="?([^";]+)"?', disposition)
        if m:
            name = m.group(1)
        return name, body

    def backup_config(self):
        return self._authed_raw("/api/configure?module=configure&action=backup")

    def restore_config(self, filename, content):
        """上传配置备份并确认恢复。恢复成功后 Lucky 会自动重启。"""
        uploaded = self._authed_upload(
            "/api/configure?module=configure&action=restore",
            filename,
            content,
            field="file",
            error_label="上传配置备份",
        )
        key = str((uploaded or {}).get("restoreConfigureKey") or "").strip()
        if not key:
            raise LuckyError("Lucky 未返回恢复凭据，无法继续恢复", "format")
        try:
            status, resp = self._authed_request(
                "/api/restoreconfigureconfirm?key=" + urllib.parse.quote(key),
                method="GET",
                timeout=max(self.timeout, 30),
            )
        except LuckyError as exc:
            if exc.kind != "network":
                raise
            # 恢复会触发 Lucky 重启，连接可能在返回前断开；此时探测后台是否恢复响应。
            for _ in range(30):
                time.sleep(0.5)
                try:
                    self._request("/api/login/challenge", timeout=5)
                    return {"key": key, "port": None, "confirmed": True, "restarted": True}
                except LuckyError:
                    continue
            return {"key": key, "port": None, "confirmed": False, "restarted": True}
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = (resp or {}).get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "恢复配置失败", "api")
        return {
            "key": key,
            "port": resp.get("port"),
            "confirmed": True,
            "restarted": True,
        }

    def coraza_instances(self):
        """读取 CorazaWAF 实例列表。"""
        resp = self._authed_get("/api/coraza/list")
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的 CorazaWAF 数据格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取 CorazaWAF 实例失败", "api")
        return resp.get("list") or []

    def coraza_instance_detail(self, key):
        resp = self._authed_get("/api/coraza/list/" + urllib.parse.quote(str(key)))
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            raise LuckyError((resp or {}).get("msg") or "读取 CorazaWAF 实例详情失败", "api")
        inst = resp.get("instance")
        if not isinstance(inst, dict):
            raise LuckyError("CorazaWAF 实例详情为空", "format")
        return inst

    def coraza_instance_create(self, name):
        status, resp = self._authed_request(
            "/api/coraza/list", method="POST", payload={"Name": name}
        )
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的 CorazaWAF 创建结果格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "创建 CorazaWAF 实例失败", "api")
        return resp

    def coraza_instance_save(self, instance):
        status, resp = self._authed_request(
            "/api/coraza/list", method="PUT", payload=instance
        )
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的 CorazaWAF 保存结果格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "保存 CorazaWAF 实例失败", "api")
        return resp

    def ssl_list(self):
        try:
            resp = self._authed_get("/api/ssl")
        except LuckyError as exc:
            if exc.kind in ("http", "format"):
                raise LuckyError("当前 Lucky 版本不支持证书接口（需要 3.0 及以上）", "unsupported")
            raise
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的证书数据格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取证书列表失败", "api")
        return resp.get("list") or []

    def ssl_detail(self, key):
        status, resp = self._authed_request("/api/ssl/" + urllib.parse.quote(str(key)))
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的证书详情格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取证书详情失败", "api")
        info = resp.get("info") or {}
        if not isinstance(info, dict) or not info:
            raise LuckyError("证书详情为空，无法编辑", "api")
        return info

    def ssl_save(self, info):
        status, resp = self._authed_request("/api/ssl", method="PUT", payload=info)
        if not isinstance(resp, dict) or resp.get("ret") != 0:
            msg = (resp or {}).get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "保存证书失败", "api")
        return resp

    def ddns_detail(self, key):
        status, resp = self._authed_request("/api/ddns/task/" + urllib.parse.quote(str(key)))
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的动态域名任务格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取动态域名任务失败", "api")
        task = resp.get("task") or {}
        if not isinstance(task, dict) or not task:
            raise LuckyError("动态域名任务详情为空", "api")
        return task, resp

    def ddns_save(self, task):
        key = str(task.get("TaskKey") or "")
        if not key:
            raise LuckyError("动态域名任务缺少 TaskKey，无法保存", "api")
        status, resp = self._authed_request(
            "/api/ddns?key=" + urllib.parse.quote(key), method="PUT", payload=task
        )
        if not isinstance(resp, dict) or resp.get("ret") != 0:
            msg = (resp or {}).get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "保存动态域名任务失败", "api")
        return resp

    def stun_rule_create(self, payload):
        status, resp = self._authed_request("/api/stunrule", method="POST", payload=payload)
        if not isinstance(resp, dict) or resp.get("ret") != 0:
            msg = (resp or {}).get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "创建 STUN 穿透规则失败", "api")
        return resp

    def stun_rule_detail(self, key):
        """读取单条 STUN 规则完整结构（写操作必须基于详情，list 是投影）。"""
        resp = self._authed_get("/api/stun/%s" % key)
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = (resp or {}).get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "读取 STUN 规则详情失败", "api")
        rule = resp.get("rule")
        if not isinstance(rule, dict):
            raise LuckyError("Lucky 返回的 STUN 规则详情格式不正确", "format")
        return rule

    def stun_rule_update(self, rule):
        status, resp = self._authed_request("/api/stunrule", method="PUT", payload=rule)
        if not isinstance(resp, dict) or resp.get("ret") != 0:
            msg = (resp or {}).get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "修改 STUN 穿透规则失败", "api")
        return resp


    def _authed_upload(self, path, filename, content, field="file", error_label="上传地址库"):
        """multipart/form-data 上传（IP 地址库文件、配置备份等）。"""
        if not self.token:
            self.login()
        boundary = "----StunLink" + secrets.token_hex(12)
        safe_name = str(filename or "file.bin").replace('"', "_")
        head = (
            "--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n" % (boundary, field, safe_name)
        ).encode("utf-8")
        body = head + content + ("\r\n--%s--\r\n" % boundary).encode("utf-8")
        url = self.base + path
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={
                "Lucky-Admin-Token": self.token,
                "Content-Type": "multipart/form-data; boundary=%s" % boundary,
                "Accept": "application/json",
            },
        )
        kwargs = {"timeout": max(self.timeout, 180)}
        if url.lower().startswith("https"):
            kwargs["context"] = self._ssl_context()
        try:
            with urllib.request.urlopen(req, **kwargs) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
        except urllib.error.URLError as exc:
            raise LuckyError("%s失败：%s" % (error_label, getattr(exc, "reason", exc)), "network")
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            raise LuckyError("%s返回的不是有效 JSON" % error_label, "format")
        if not isinstance(data, dict) or data.get("ret") not in (0, None):
            msg = data.get("msg") if isinstance(data, dict) else None
            raise LuckyError(msg or ("%s失败" % error_label), "api")
        return data

    def ipdb_upload(self, filename, content):
        return self._authed_upload("/api/ipdb/upload", filename, content)

    def ipdb_items(self):
        resp = self._authed_get("/api/ipdb/items")
        if not isinstance(resp, dict):
            raise LuckyError("Lucky 返回的 IP 地址库数据格式不正确", "format")
        if resp.get("ret") not in (0, None):
            raise LuckyError(resp.get("msg") or "读取 IP 地址库失败", "api")
        return resp.get("list") or []

    def ipdb_valid_files(self, key=""):
        resp = self._authed_get("/api/ipdb/avalidDBFiles?key=" + urllib.parse.quote(str(key or "")))
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            return []
        return resp.get("list") or []

    def ipdb_update(self, key):
        status, resp = self._authed_request(
            "/api/ipdb/update/" + urllib.parse.quote(str(key)), method="POST",
            payload={}, timeout=max(self.timeout, 600))
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "触发地址库更新失败", "api")
        return resp

    def ipdb_item_create(self, payload):
        status, resp = self._authed_request("/api/ipdb/item", method="POST", payload=payload)
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "创建 IP 地址库失败", "api")
        return resp

    def ipdb_item_update(self, payload):
        status, resp = self._authed_request("/api/ipdb/item", method="PUT", payload=payload)
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "更新 IP 地址库失败", "api")
        return resp

    def ipdb_update_policy(self, key, naming="versioned", retention="previous"):
        try:
            state = self._authed_get("/api/ipdb/update-policy/" + key)
            revision = int((state.get("state") or {}).get("revision") or 0)
            status, resp = self._authed_request(
                "/api/ipdb/update-policy/" + key, method="PUT",
                payload={"policy": {"naming": naming, "retention": retention},
                         "revision": revision, "acknowledged": True})
            if isinstance(resp, dict) and resp.get("ret") == 0:
                return resp
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "保存地址库文件策略失败", "api")
        except LuckyError:
            raise
        except Exception as exc:
            raise LuckyError("保存地址库文件策略失败：%s" % exc, "api")

    def ipdb_update_source(self, key):
        resp = self._authed_get("/api/ipdb/update-source/" + urllib.parse.quote(str(key)))
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "读取地址库更新源失败", "api")
        return (resp.get("state") or {})

    def ipdb_update_source_save(self, key, options, revision):
        status, resp = self._authed_request(
            "/api/ipdb/update-source/" + urllib.parse.quote(str(key)),
            method="PUT", payload={"options": options, "revision": int(revision or 1)},
        )
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "保存地址库更新源失败", "api")
        return resp

    def netinterfaces(self):
        resp = self._authed_get("/api/netinterfaces")
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "读取网络接口失败", "api")
        return resp

    def ipfilter_rule(self, key):
        resp = self._authed_get("/api/ipfliter/list/" + urllib.parse.quote(str(key)))
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "读取 IP 过滤规则失败", "api")
        rule = resp.get("rule")
        if not isinstance(rule, dict):
            raise LuckyError("IP 过滤规则详情为空", "format")
        return rule

    def ipfilter_add_subrule(self, key, subrule):
        status, resp = self._authed_request(
            "/api/ipfliter/list/" + urllib.parse.quote(str(key)),
            method="POST", payload=subrule,
        )
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "新增白名单子规则失败", "api")
        return resp

    def ipfilter_del_subrule(self, key, sub_key):
        status, resp = self._authed_request(
            "/api/ipfliter/list/%s/%s" % (urllib.parse.quote(str(key)), urllib.parse.quote(str(sub_key))),
            method="DELETE",
        )
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "删除白名单子规则失败", "api")
        return resp

    def cron_list(self):
        resp = self._authed_get("/api/cron/list")
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "读取计划任务失败", "api")
        return resp.get("list") or []

    def cron_create(self, job):
        status, resp = self._authed_request("/api/cron/list", method="POST", payload=job)
        if not isinstance(resp, dict) or resp.get("ret") not in (0, None):
            msg = resp.get("msg") if isinstance(resp, dict) else None
            raise LuckyError(msg or "创建计划任务失败", "api")
        return resp

    def info(self):
        resp = self._authed_get("/api/info")
        return resp if isinstance(resp, dict) else {}

    def version(self):
        resp = self._authed_get("/api/status")
        if isinstance(resp, dict):
            for key in ("version", "Version", "ver"):
                if resp.get(key):
                    return str(resp[key])
        return ""

    def test(self):
        enabled, rules, stats = self.stun_rules()
        return {
            "module_enabled": enabled,
            "rule_count": len(rules),
            "legacy": self.legacy,
        }


# --------------------------------------------------------------------------
# Bing 每日壁纸（内存缓存，按自然日更新）
# --------------------------------------------------------------------------
WALLPAPER_LOCK = threading.Lock()
WALLPAPER_CACHE = {
    "day": "",
    "image": b"",
    "ctype": "image/jpeg",
    "copyright": "",
}


def _http_get(url, timeout=12):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36",
        "Accept": "application/json,image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), resp.headers.get("Content-Type") or ""


def get_bing_wallpaper():
    """读取 Bing 每日壁纸；成功时返回缓存字典，失败时抛出异常。"""
    day = time.strftime("%Y%m%d")
    with WALLPAPER_LOCK:
        if WALLPAPER_CACHE["day"] == day and WALLPAPER_CACHE["image"]:
            return dict(WALLPAPER_CACHE)

    meta_raw, _ = _http_get(
        "https://www.bing.com/HPImageArchive.aspx?format=js&idx=0&n=1&mkt=zh-CN",
        timeout=10,
    )
    meta = json.loads(meta_raw.decode("utf-8", "ignore"))
    images = meta.get("images") or []
    if not images:
        raise RuntimeError("Bing 壁纸接口未返回图片")
    item = images[0]
    rel = str(item.get("url") or "")
    if not rel:
        raise RuntimeError("Bing 壁纸地址为空")
    if rel.startswith("//"):
        img_url = "https:" + rel
    elif rel.startswith("http"):
        img_url = rel
    else:
        img_url = "https://www.bing.com" + rel
    image, ctype = _http_get(img_url, timeout=15)
    if len(image) < 10000:
        raise RuntimeError("Bing 壁纸内容异常")
    if not ctype.startswith("image/"):
        ctype = "image/jpeg"
    data = {
        "day": day,
        "image": image,
        "ctype": ctype,
        "copyright": str(item.get("copyright") or ""),
    }
    with WALLPAPER_LOCK:
        WALLPAPER_CACHE.update(data)
    return dict(data)


# --------------------------------------------------------------------------
# 存储
# --------------------------------------------------------------------------
class Store:
    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "config.json")
        self.secret_path = os.path.join(data_dir, "vault.key")
        self.lock = threading.RLock()
        self.secret = self._load_secret()
        self.data = self._load()

    def _load_secret(self):
        if os.path.exists(self.secret_path):
            with open(self.secret_path, "rb") as f:
                raw = f.read()
            if len(raw) >= 32:
                return raw
        raw = secrets.token_bytes(48)
        fd = os.open(self.secret_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        try:
            os.chmod(self.secret_path, 0o600)
        except Exception:
            pass
        return raw

    def _default(self):
        return {
            "unlock": None,
            "settings": {
                "lucky_url": "",
                "lucky_user": "",
                "lucky_pass_enc": "",
                "skip_tls_verify": True,
                "omit_default_port": True,
                "refresh_interval": 15,
                "auto_refresh": False,
                "site_scheme": "https",
                "site_order": {},
                "glass_alpha": 0.5,
                "glass_blur": 10,
                "bg_blur": 0,
                "wallpaper_enabled": True,
                "settings_v": 9,
            },
        }

    def _load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                base = self._default()
                base.update({k: v for k, v in data.items() if k in ("unlock", "settings")})
                base["settings"] = {**self._default()["settings"], **(data.get("settings") or {})}
                # 自 1.4.6 起彻底取消定时刷新，只在解锁/打开应用时读取一次，
                # 避免后台定时登录把用户正在使用的 Lucky 网页后台挤下线。
                try:
                    settings_v = int((data.get("settings") or {}).get("settings_v", 1) or 1)
                except Exception:
                    settings_v = 1
                if settings_v < 9:
                    base["settings"]["auto_refresh"] = False
                    base["settings"]["refresh_interval"] = 15
                    base["settings"]["settings_v"] = 9
                return base
            except Exception as exc:
                log("配置读取失败，使用默认配置：%s" % exc)
        return self._default()

    def save(self):
        with self.lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    # 密码字段加解密
    @property
    def vault_key(self):
        return derive_key(self.secret)

    def set_lucky_password(self, plain):
        if plain is None:
            return
        if plain == "":
            self.data["settings"]["lucky_pass_enc"] = ""
        else:
            self.data["settings"]["lucky_pass_enc"] = vault_encrypt(self.vault_key, plain)

    def get_lucky_password(self):
        blob = self.data["settings"].get("lucky_pass_enc") or ""
        if not blob:
            return ""
        try:
            return vault_decrypt(self.vault_key, blob)
        except Exception:
            log("Lucky 密码解密失败，可能是密钥文件被更换")
            return ""


STORE = None


# --------------------------------------------------------------------------
# 会话
# --------------------------------------------------------------------------
def _token_version():
    """令牌版本号：绑定当前访问密码哈希，改密后旧令牌自动失效。"""
    pwd = ""
    try:
        if STORE is not None:
            pwd = STORE.data.get("unlock") or ""
    except Exception:
        pwd = ""
    return hashlib.sha256(("stunlink-token-v1|" + str(pwd)).encode("utf-8")).hexdigest()[:16]


def _token_secret():
    try:
        if STORE is not None and getattr(STORE, "secret", None):
            return STORE.secret
    except Exception:
        pass
    return b"stunlink-fallback-secret"


class Sessions:
    """自 1.4.14 起令牌改为自校验签名串（HMAC），不再依赖进程内存。

    服务重启（procd 重启、开机、升级）后已解锁状态依然有效，
    避免出现“输入密码后又反复被要求输入密码”的循环。
    """

    def __init__(self, ttl=12 * 3600):
        self.ttl = ttl
        self.fails = {}
        self.revoked = {}
        self.lock = threading.Lock()

    def create(self):
        exp = int(time.time()) + self.ttl
        body = "v1.%d.%s" % (exp, _token_version())
        sig = hmac.new(_token_secret(), body.encode("utf-8"), hashlib.sha256).hexdigest()[:40]
        raw = ("%s.%s" % (body, sig)).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    def _parse(self, token):
        try:
            pad = "=" * (-len(token) % 4)
            raw = base64.urlsafe_b64decode((token + pad).encode("ascii")).decode("utf-8")
            ver, exp, ver_hash, sig = raw.split(".")
            expect = hmac.new(
                _token_secret(), ("%s.%s.%s" % (ver, exp, ver_hash)).encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()[:40]
            if not hmac.compare_digest(expect, sig):
                return None
            if int(exp) < time.time():
                return None
            if ver_hash != _token_version():
                return None
            return int(exp)
        except Exception:
            return None

    def valid(self, token):
        if not token:
            return False
        with self.lock:
            now = time.time()
            for key in [k for k, v in self.revoked.items() if v < now]:
                self.revoked.pop(key, None)
            if token in self.revoked:
                return False
        return self._parse(token) is not None

    def drop(self, token):
        if not token:
            return
        exp = self._parse(token)
        with self.lock:
            self.revoked[token] = exp if exp else time.time() + self.ttl

    def note_fail(self, ip):
        with self.lock:
            rec = self.fails.setdefault(ip, [0, 0])
            if rec[1] > time.time():
                return int(rec[1] - time.time())
            rec[0] += 1
            if rec[0] >= 5:
                rec[0] = 0
                rec[1] = time.time() + 60
                return 60
            return 0

    def clear_fail(self, ip):
        with self.lock:
            self.fails.pop(ip, None)


SESS = Sessions()


# --------------------------------------------------------------------------
# 域名组合
# --------------------------------------------------------------------------
def slugify(text):
    text = (text or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:32]


def split_addr(addr):
    """'1.2.3.4:22955' -> ('1.2.3.4', '22955')，兼容 IPv6。"""
    addr = (addr or "").strip()
    if not addr:
        return "", ""
    m = re.match(r"^\[([0-9a-fA-F:]+)\]:(\d+)$", addr)
    if m:
        return m.group(1), m.group(2)
    if addr.count(":") == 1:
        host, port = addr.rsplit(":", 1)
        return host, port if port.isdigit() else port
    return addr, ""


def _clean_domain(value):
    """把子规则里的域名条目整理成纯域名：去掉 scheme、路径与写死的端口。"""
    d = (value or "").strip().strip(",;")
    if not d:
        return ""
    d = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", d)
    d = d.split("/")[0].split("?")[0]
    if d.startswith("["):  # IPv6 字面量
        return d
    if d.count(":") == 1:
        host, port = d.rsplit(":", 1)
        if port.isdigit():
            d = host
    return d.strip(".").lower()


def _rule_domains(sub):
    out = []
    for raw in (sub.get("Domains") or []):
        d = _clean_domain(raw)
        if d and d not in out:
            out.append(d)
    return out


_DEFAULT_LINES = ("", "0", "default", "defaults", "default_view", "defaultview",
                  "auto", "默认", "默认线路", "自动", "-1", "none", "null")

_DOMAIN_RE = re.compile(r"^(?:\*\.)?(?:[A-Za-z0-9_](?:[A-Za-z0-9_\-]*[A-Za-z0-9_])?\.)+[A-Za-z]{2,}$")


def _line_is_default(value):
    """线路字段为空或默认值 => 默认线路。"""
    if value is None:
        return True
    v = str(value).strip().lower()
    return v in _DEFAULT_LINES


def _scalar_by_key(node, needles):
    """在 dict 中按 key 关键字找第一个标量值。"""
    if not isinstance(node, dict):
        return None
    for k, v in node.items():
        if isinstance(v, (dict, list)):
            continue
        if any(n in str(k).lower() for n in needles):
            return v
    return None


def ddns_ipv4_domains(resp, limit=20, only_default=True):
    """从 /api/ddnstasklist 响应中提取 IPv4(A) + 默认线路的域名。

    Lucky 各版本字段命名略有差异，这里按「记录节点」识别：
      - 域名：节点内任何含 domain 的键，值为域名（字符串或字符串数组）
      - 类型：节点内 type / recordType，AAAA 或 IPv6 直接排除
      - 线路：节点或父节点内任何含 line 的键，空 / 0 / default / default_view 视为默认线路
    找不到线路字段时按默认线路处理（宁可多展示，不误删）。
    """
    found = []

    def add(domain, rtype, line, task, hint_v4):
        d = _clean_domain(domain)
        if not d or not _DOMAIN_RE.match(d):
            return
        # 一键配置生成的 *.STUN.* 记录不参与基线域名推导，避免重复执行时逐层嵌套
        if d.lower().startswith("*.stun."):
            return
        rt = str(rtype or "").strip().upper()
        if "IPV6" in rt or rt.startswith("AAAA"):
            return
        if rt and rt not in ("A", "A(IPV4)", "IPV4", "IPV4ADDRESS", "1"):
            return
        if not rt and not hint_v4:
            return
        if only_default and not _line_is_default(line):
            return
        if any(x["domain"] == d for x in found):
            return
        wildcard = d.startswith("*.")
        base = d[2:] if wildcard else d
        if not base:
            return
        found.append({
            "domain": d,
            "base": base,
            "wildcard": wildcard,
            "task": task or "",
            "type": "A",
        })

    def visit(node, task="", parent_line=None, parent_type=None):
        if isinstance(node, dict):
            t = task or str(node.get("TaskName") or node.get("Name") or "").strip()
            rtype = None
            for k, v in node.items():
                if str(k).lower() in ("type", "recordtype", "rtype"):
                    rtype = v
                    break
            if rtype is None:
                rtype = parent_type
            line = _scalar_by_key(node, ("line",))
            if line is None:
                line = parent_line
            keys = [str(k).lower() for k in node.keys()]
            hint_v4 = any("ipv4" in k for k in keys) and not any("ipv6" in k for k in keys)
            domains = []
            for k, v in node.items():
                if "domain" not in str(k).lower():
                    continue
                if isinstance(v, str):
                    domains.append(v)
                elif isinstance(v, list):
                    domains.extend([x for x in v if isinstance(x, str)])
            if domains:
                for d in domains:
                    add(d, rtype, line, t, hint_v4)
                if rtype or line is not None or hint_v4:
                    # 已是记录节点，域名列表不再向下递归，避免把域名当任务名
                    for k, v in node.items():
                        if isinstance(v, (dict, list)) and "domain" not in str(k).lower():
                            visit(v, t, line, rtype)
                    return
            for v in node.values():
                visit(v, t, line, rtype)
        elif isinstance(node, list):
            for v in node:
                visit(v, task, parent_line, parent_type)

    visit(resp)
    return found[:limit]


def match_ddns_domain(domain, ddns_domains):
    """Web 服务子规则域名是否落在动态域名的 IPv4 记录内（支持 *. 通配）。"""
    d = _clean_domain(domain)
    if not d:
        return None
    for item in (ddns_domains or []):
        base = (item.get("base") or "").strip().lower()
        if not base:
            continue
        if item.get("wildcard"):
            if d == base or d.endswith("." + base):
                return item
        elif d == (item.get("domain") or "").strip().lower():
            return item
    return None


def _is_ipv4_rule(rule):
    """Network: tcp4/udp4 为仅 IPv4；tcp/udp/空 表示 IPv4&IPv6，同样适用于 IPv4。"""
    net = str(rule.get("Network") or "").strip().lower()
    if net.endswith("6"):
        return False
    return True


def _port_of(addr):
    """从 127.0.0.1:8080 / http://127.0.0.1:8080 / [::1]:8080 中取端口。"""
    a = str(addr or "").strip()
    if not a:
        return ""
    if "://" in a:
        try:
            from urllib.parse import urlsplit
            port = urlsplit(a).port
            if port:
                return str(port)
        except Exception:
            pass
        a = a.split("://", 1)[1]
    a = a.split("/", 1)[0].split("?", 1)[0]
    _, port = split_addr(a)
    return port


def sub_ports(web_rule, sub):
    """子规则自身后端地址端口（精确匹配），返回 (own_ports, fallback_ports)。

    own_ports：子规则 Locations 里的端口，STUN 映射到该端口说明这条子规则被穿透；
    fallback_ports：主规则监听端口，作为兜底（整条主规则共用一个公网端口时使用）。
    """
    own = []
    for loc in ((sub or {}).get("Locations") or []):
        p = _port_of(loc)
        if p and p not in own:
            own.append(p)
    fb = []
    lp = str(web_rule.get("ListenPort") or "").strip()
    if lp:
        fb.append(lp)
    return own, fb


def match_stun_rules(ports, stun_rules):
    """按端口把 Web 服务子规则与 STUN 规则关联：STUN 目标端口/本地端口命中任一端口即算。"""
    ports = [str(p) for p in (ports or []) if str(p)]
    hits = []
    if not ports:
        return hits
    for r in stun_rules:
        if not r.get("Enable"):
            continue
        if not (r.get("PublicAddr") or "").strip():
            continue
        rports = [_port_of(t) for t in (r.get("TargetAddrList") or [])]
        rports.append(str(r.get("StunLocalPort") or ""))
        if not [x for x in rports if x and x in ports]:
            continue
        hits.append(r)
    # IPv4 公网地址优先
    hits.sort(key=lambda r: 0 if "." in split_addr(r.get("PublicAddr"))[0] else 1)
    return hits


def compose_url(domain, port, scheme, settings):
    domain = (domain or "").strip()
    port = str(port or "").strip()
    if not domain:
        return ""
    scheme = (scheme or "https").lower()
    omit = bool(settings.get("omit_default_port", True))
    if omit and ((scheme == "https" and port == "443") or (scheme == "http" and port == "80")):
        return "%s://%s" % (scheme, domain)
    if not port:
        return "%s://%s" % (scheme, domain)
    return "%s://%s:%s" % (scheme, domain, port)


def ddns_bases(ddns_domains):
    """把动态域名记录转成可匹配的根后缀：*.v4.example.xyz -> v4.example.xyz"""
    bases = []
    for item in (ddns_domains or []):
        b = (item.get("base") or "").strip().lower()
        if b and b not in bases:
            bases.append(b)
    return bases


_V4_SEG_RE = re.compile(r"\.(v4\.[a-z0-9\-]+\.[a-z]{2,})$", re.I)


def derive_v4_bases(web_rules):
    """读不到动态域名接口时，从 Web 服务域名里推导 v4 根后缀（xxx.v4.example.xyz）。"""
    bases = []
    for rule in web_rules or []:
        for sub in (rule.get("ProxyList") or []):
            for d in _rule_domains(sub):
                m = _V4_SEG_RE.search(d)
                if m:
                    b = m.group(1).lower()
                    if b not in bases:
                        bases.append(b)
    return bases


def domain_under(domain, bases):
    """域名是否属于某个根后缀（支持根后缀本身，忽略泛域名条目）。"""
    d = _clean_domain(domain)
    if not d or d.startswith("*."):
        return False
    if not bases:
        return True
    for b in bases:
        if d == b or d.endswith("." + b):
            return True
    return False


def public_stun_candidates(stun_rules):
    """启用的 STUN 规则中，已取得 IPv4 公网地址的候选，返回 [(rule, ip, port)]。"""
    out = []
    for r in stun_rules or []:
        if not r.get("Enable"):
            continue
        ip, port = split_addr((r.get("PublicAddr") or "").strip())
        if not port:
            continue
        if "." not in ip:
            continue
        out.append((r, ip, port))
    return out


# --------------------------------------------------------------------------
# 一键 STUN 配置
# --------------------------------------------------------------------------
_STUN_SERVERS = ["stun.qq.com:3478", "stun.nextcloud.com:3478"]
_STUN_OPTIONS = {
    "DisableSelfForwardingCheck": False, "SingleProxyMaxTCPConnections": 256,
    "SingleProxyMaxUDPReadTargetDatagoroutineCount": 32, "UDPShortMode": False,
    "SafeMode": "blacklist", "SecurityGroupKeys": [], "SecurityGroupAccessMode": "disabled",
    "SecurityGroupRefreshOnTraffic": False, "TCPListenTLS": False, "TCPRelayTLS": False,
    "TCPRelayTLSServerName": "", "TCPRelayTLSInsecureSkipVerify": False,
    "TCPAcceptProxyProtocolV2": False, "TCPProxyProtocolV2": False,
    "TCPStreamEncryptionSource": False, "TCPStreamEncryptionAccept": False,
    "TCPStreamEncryptionKey": "", "SinglePortSpeedLimit": False, "SinglePortSendSpeedLimit": 0,
    "SinglePortReceSpeedLimit": 0, "RuleSpeedLimit": False, "RuleSendSpeedLimit": 0,
    "RuleReceSpeedLimit": 0, "UDPSessionTimeout": 30000, "UDPPacketSourceEncryption": False,
    "UDPPacketAcceptEncryption": False, "UDPPacketEncryptionKey": "", "UDPPacketSize": 1500,
}


def stun_domain_for(domain):
    """example.top -> *.stun.example.top；*.example.top -> *.stun.example.top；已含 stun. 前缀返回空"""
    d = _clean_domain(domain)
    if not d:
        return ""
    base = d[2:] if d.startswith("*.") else d
    if not base or base.startswith("stun."):
        return ""
    return "*.stun." + base


def _cert_domain_field(info):
    """返回 (字段名, 域名数组)；读取证书「域名/IP 列表」。"""
    ext = info.get("ExtParams")
    if isinstance(ext, str):
        try:
            ext = json.loads(ext)
        except Exception:
            ext = {}
    if not isinstance(ext, dict):
        ext = {}
    for key in ("acmeDomains", "AcmeDomains", "ACMEDomains"):
        v = ext.get(key)
        if isinstance(v, list):
            return key, [x for x in v if isinstance(x, str)]
        if isinstance(v, str) and v.strip():
            return key, [x for x in re.split(r"[\s,;]+", v) if x.strip()]
    ci = info.get("CertsInfo") or {}
    if isinstance(ci, dict):
        for key in ("Domains", "domains", "SANs", "Sans"):
            v = ci.get(key)
            if isinstance(v, list) and v:
                return "acmeDomains", [x for x in v if isinstance(x, str)]
    return "", []


def _record_names(task):
    """收集任务内已有记录的完整域名，用于去重。"""
    names = set()

    def visit(node):
        if isinstance(node, dict):
            for k, v in node.items():
                kl = str(k).lower()
                if "domain" in kl:
                    if isinstance(v, str):
                        names.add(v.strip().lower().lstrip("*."))
                    elif isinstance(v, list):
                        for x in v:
                            if isinstance(x, str):
                                names.add(x.strip().lower().lstrip("*."))
                if isinstance(v, (dict, list)):
                    visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)

    visit(task)
    return names


def web_front_domain_additions(domains, bases):
    """为 Web 子规则前端地址生成 <一级前缀>.stun.<根域名> 域名。

    只处理动态域名 IPv4 记录对应的根域名，且只处理一层子域名，
    因为证书里的 *.stun.<根域名> 只覆盖一层。
    """
    adds = []
    ordered = sorted([b for b in (bases or []) if b], key=len, reverse=True)
    for raw in domains or []:
        d = _clean_domain(raw)
        if not d or d.startswith("*."):
            continue
        dl = d.lower()
        for base in ordered:
            bl = base.lower()
            if dl == bl or not dl.endswith("." + bl):
                continue
            prefix = d[: -(len(base) + 1)]
            if not prefix or "." in prefix:
                break
            if prefix.lower() == "stun":
                break
            cand = prefix + ".stun." + base
            if cand.lower() not in [x.lower() for x in adds]:
                adds.append(cand)
            break
    return adds


def web_sub_domains(web_rules):
    """收集 Web 服务中启用子规则的域名，用于生成具体域名的 DDNS 记录。"""
    out = []
    for rule in web_rules or []:
        if not isinstance(rule, dict) or not rule.get("Enable", True):
            continue
        for sub in rule.get("ProxyList") or []:
            if not isinstance(sub, dict) or not sub.get("Enable", True):
                continue
            for raw in sub.get("Domains") or []:
                d = _clean_domain(raw)
                if not d or not _DOMAIN_RE.match(d):
                    continue
                if d.startswith("*.") or d.lower().startswith("*.stun."):
                    continue
                if d not in out:
                    out.append(d)
    return out


def _ddns_task_items(resp):
    if isinstance(resp, dict):
        for key in ("data", "list", "tasks"):
            v = resp.get(key)
            if isinstance(v, list):
                out = [x for x in v if isinstance(x, dict) and (x.get("TaskKey") or x.get("Key"))]
                if out:
                    return out
    return []


def _task_ipv4_item(task):
    """取任务内 IPv4 记录，通配记录优先；优先默认线路，没有默认线路时回退到任意线路。"""
    found = ddns_ipv4_domains(task, limit=50)
    if not found:
        found = ddns_ipv4_domains(task, limit=50, only_default=False)
        for item in found:
            item["non_default"] = True
    if not found:
        return None
    for item in found:
        if item.get("wildcard"):
            return item
    return found[0]


def _record_ttl(task):
    """沿用任务内已有记录的合法 TTL，取不到时用 600 秒。"""
    def visit(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if str(key).lower() == "ttl":
                    try:
                        num = int(str(value).strip())
                    except Exception:
                        num = -1
                    if 1 <= num <= 2147483647:
                        raise StopIteration(num)
                if isinstance(value, (dict, list)):
                    visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    try:
        visit(task)
    except StopIteration as stop:
        return int(stop.value)
    return 600


def stun_rule_payload(name, port):
    return {
        "Name": name, "Key": "", "Enable": True, "UseGlobalStunServerList": True,
        "DiaglogShowMode": "simple", "StunHeartbeatInterval": 2300, "StunTimeout": 3000,
        "StunRetryInterval": 3000, "StunAutoRetry": True, "AutoAddPubAddrWhiteList": False,
        "StunType": "tcp4", "StunListenType": "ip", "SpecifyNetworkInterface": "",
        "NetworkInterfaceReg": "", "ListenIP": "", "AutoOptionsFirewall": True, "ListenPort": 0,
        "NatPMP": False, "UPnPGawayIP": "", "NatPMPGateway": "", "UPnP": False,
        "UPnPLocalPort": 0, "UPnpLocalHost": "", "UPnPInternalClientIP": "",
        "UpnPDiyControlAPIUrl": "", "DisableStunAvalidCheck": False, "DisablePortForward": False,
        "TargetAddressList": ["127.0.0.1"], "TargetPort": int(port), "LogLevel": 4,
        "AccessLogMaxNum": 128, "WebListShowLastLogMaxCount": 20, "Options": dict(_STUN_OPTIONS),
        "StunServerList": list(_STUN_SERVERS), "TcpKeepAliveServerList": [],
        "GlobalWebhook": False, "WebhookEnable": False, "WebhookProxy": "", "WebhookCallTime": "",
        "WebhookCallResult": False, "WebhookCallErrorMsg": "", "WebhookCallHistroy": None,
    }


def oneclick_stun_config(client, backup_dir):
    """备份 -> 证书追加 *.stun 域名 -> Web 主规则监听类型全选 -> 按 Web 端口建 STUN 规则 -> 动态域名新增 A 记录。"""
    steps = []

    def new_step(sid, title):
        step = {"id": sid, "title": title, "ok": True, "message": "", "items": []}
        steps.append(step)
        return step

    # 1. 备份配置
    step = new_step("backup", "备份 Lucky 配置")
    backup_info = {}
    try:
        os.makedirs(backup_dir, exist_ok=True)
        name, blob = client.backup_config()
        if not blob:
            raise LuckyError("备份接口返回空内容", "api")
        fname = re.sub(r"[^A-Za-z0-9._-]", "_", name or "")
        if not fname:
            fname = "lucky_backup_%s.zip" % time.strftime("%Y%m%d_%H%M%S")
        with open(os.path.join(backup_dir, fname), "wb") as fp:
            fp.write(blob)
        backup_info = {"name": fname, "size": len(blob)}
        step["message"] = "已备份 %s（%d KB），可在下方下载到本机" % (
            fname, max(1, len(blob) // 1024))
    except Exception as exc:
        step["ok"] = False
        step["message"] = "备份失败：%s" % exc
        return {"ok": False, "steps": steps,
                "error": "配置备份失败，已中止后续改动，避免无备份操作。"}

    # 2. 证书追加 *.stun 域名
    step = new_step("cert", "SSL/TLS 证书追加 *.stun 域名")
    try:
        certs = client.ssl_list()
        if not certs:
            step["message"] = "证书列表为空，已跳过（请先在 Lucky 中创建并签发证书）"
        for c in certs:
            key = str(c.get("Key") or "")
            label = c.get("Remark") or key
            try:
                info = client.ssl_detail(key)
                field, domains = _cert_domain_field(info)
                clean = []
                for d in domains:
                    d2 = _clean_domain(d)
                    if d2 and d2 not in clean:
                        clean.append(d2)
                if not clean:
                    step["items"].append({"ok": False,
                                          "text": "证书「%s」未读取到域名/IP 列表，已跳过" % label})
                    continue
                lowered = [d.lower() for d in clean]
                additions = []
                for d in clean:
                    nd = stun_domain_for(d)
                    if nd and nd.lower() not in lowered and nd.lower() not in [x.lower() for x in additions]:
                        additions.append(nd)
                if not additions:
                    step["items"].append({"ok": True,
                                          "text": "证书「%s」已包含 *.stun 域名，无需修改" % label})
                    continue
                merged = clean + additions
                if field == "acmeDomains":
                    ext = info.get("ExtParams")
                    if not isinstance(ext, dict):
                        ext = {}
                    ext["acmeDomains"] = merged
                    info["ExtParams"] = ext
                    client.ssl_save(info)
                    step["items"].append({"ok": True,
                                          "text": "证书「%s」已追加：%s" % (label, "、".join(additions))})
                else:
                    step["items"].append({"ok": False,
                                          "text": "证书「%s」不是 ACME 证书（无域名列表字段），已跳过" % label})
            except Exception as exc:
                step["items"].append({"ok": False, "text": "证书「%s」处理失败：%s" % (label, exc)})
        if step["items"]:
            step["ok"] = any(x["ok"] for x in step["items"])
        elif not step["message"]:
            step["message"] = "已处理 %d 个证书" % len(certs)
    except Exception as exc:
        step["ok"] = False
        step["message"] = "证书处理失败：%s" % exc

    # 3. Web 服务主规则监听类型全选（IPv4 + IPv6）
    step = new_step("listen", "Web 服务主规则监听类型全选")
    try:
        rules = client.web_rules()
        if not rules:
            step["message"] = "Web 服务规则为空，已跳过"
        changed = 0
        for rule in rules:
            rkey = str(rule.get("RuleKey") or "")
            rname = str(rule.get("RuleName") or rkey)
            if not rkey:
                step["items"].append({"ok": False,
                                      "text": "规则「%s」缺少 RuleKey，已跳过" % rname})
                continue
            try:
                detail = client.web_rule_detail(rkey)
                network = str(detail.get("Network") or "").strip().lower()
                if network == "tcp":
                    step["items"].append({"ok": True,
                                          "text": "规则「%s」监听类型已是 IPv4+IPv6（全选），无需修改" % rname})
                    continue
                detail["Network"] = "tcp"
                client.web_rule_save(detail)
                changed += 1
                old_label = {"tcp4": "仅 IPv4", "tcp6": "仅 IPv6"}.get(network, network or "未设置")
                step["items"].append({"ok": True,
                                      "text": "规则「%s」监听类型已由「%s」改为「IPv4+IPv6（全选）」" % (
                                          rname, old_label)})
            except Exception as exc:
                step["items"].append({"ok": False,
                                      "text": "规则「%s」监听类型处理失败：%s" % (rname, exc)})
        if changed:
            step["message"] = "已更新 %d 条 Web 服务主规则" % changed
        if step["items"]:
            step["ok"] = any(x["ok"] for x in step["items"])
    except Exception as exc:
        step["ok"] = False
        step["message"] = "Web 服务主规则监听类型处理失败：%s" % exc

    # 4. 按 Web 服务监听端口创建 STUN 穿透规则
    step = new_step("stun", "创建 STUN 穿透规则")
    created_ports = []
    try:
        web_rules = client.web_rules()
        ports = []
        for rule in web_rules:
            try:
                p = int(str(rule.get("ListenPort") or 0).strip())
            except Exception:
                p = 0
            if p > 0 and p not in ports:
                ports.append(p)
        if not ports:
            step["message"] = "Web 服务未读取到监听端口，已跳过"
        _, stun_rules, _stats = client.stun_rules()
        # 目标端口 -> 已有规则。STUN 的「本地端口」必须留空（由 Lucky 自动分配），
        # 只有目标端口才对应 Web 服务监听端口，避免与 Web 服务抢同一端口导致穿透失败。
        by_target, used_names = {}, set()
        for rule in stun_rules:
            used_names.add(str(rule.get("Name") or "").strip().lower())
            targets = [_port_of(t) for t in (rule.get("TargetAddrList") or [])]
            try:
                tp = int(str(rule.get("TargetPort") or 0).strip())
                if tp > 0:
                    targets.append(str(tp))
            except Exception:
                pass
            for tp in targets:
                if tp:
                    by_target.setdefault(int(tp), rule)
        seq = 1
        for port in ports:
            exist = by_target.get(port)
            if exist:
                rname0 = str(exist.get("Name") or "")
                fixed = False
                if str(exist.get("StunLocalPort") or "").strip() == str(port):
                    try:
                        detail0 = client.stun_rule_detail(str(exist.get("Key") or ""))
                        detail0["ListenPort"] = 0
                        client.stun_rule_update(detail0)
                        fixed = True
                    except Exception as exc:
                        step["items"].append({"ok": False,
                                              "text": "端口 %d 已有规则「%s」，但本地端口修正失败：%s" % (
                                                  port, rname0, exc)})
                        continue
                created_ports.append({"name": rname0 or "STUN", "port": port})
                step["items"].append({"ok": True,
                                      "text": "端口 %d 已有 STUN 规则「%s」，跳过%s" % (
                                          port, rname0, "（已把本地端口改为留空自动分配）" if fixed else "")})
                continue
            name = "STUN" if seq == 1 else "STUN-%d" % seq
            while name.lower() in used_names:
                seq += 1
                name = "STUN" if seq == 1 else "STUN-%d" % seq
            try:
                client.stun_rule_create(stun_rule_payload(name, port))
                used_names.add(name.lower())
                created_ports.append({"name": name, "port": port})
                step["items"].append({"ok": True,
                                      "text": "已创建规则「%s」：本地端口留空（自动分配）→ 127.0.0.1:%d" % (
                                          name, port)})
            except Exception as exc:
                step["items"].append({"ok": False,
                                      "text": "端口 %d 创建规则失败：%s" % (port, exc)})
            seq += 1
        if step["items"]:
            step["ok"] = any(x["ok"] for x in step["items"])
    except Exception as exc:
        step["ok"] = False
        step["message"] = "STUN 规则创建失败：%s" % exc

    # 5. 动态域名新增 *.STUN.<任务域名> A 记录（只加泛域名）
    step = new_step("ddns", "动态域名新增 *.STUN 泛域名记录")
    var_name = "{STUN_%s_IP}" % (created_ports[0]["name"] if created_ports else "STUN")
    stun_bases = []
    try:
        tasks = _ddns_task_items(client.ddns_tasklist())
        if not tasks:
            step["message"] = "未读取到动态域名任务，已跳过（请先在 Lucky 中创建任务并添加记录）"
        for t in tasks:
            tkey = str(t.get("TaskKey") or t.get("Key") or "")
            tname = str(t.get("TaskName") or t.get("Name") or tkey)
            try:
                task, _raw = client.ddns_detail(tkey)
                item = _task_ipv4_item(task)
                if not item:
                    step["items"].append({"ok": False,
                                          "text": "任务「%s」没有 IPv4 · 默认线路记录，已跳过" % tname})
                    continue
                new_name = "*.STUN." + item["base"]
                if item["base"] not in stun_bases:
                    stun_bases.append(item["base"])
                existing = _record_names(task)
                records = task.get("Records")
                if not isinstance(records, list):
                    records = []
                    task["Records"] = records
                line = ""
                ttl = _record_ttl(task)
                added = []
                if new_name.lower().lstrip("*.") not in existing:
                    records.append({
                        "Key": "",
                        "Enable": True,
                        "Remark": "stun",
                        "Type": "A",
                        "Line": line,
                        "DomainName": new_name,
                        "SubDomain": "",
                        "RecordHistory": [],
                        "SyncRecordData": {
                            "type": "A",
                            "remark": "stun",
                            "fullDomainName": new_name,
                            "ipv4Address": var_name,
                            "ipv6Address": "",
                            "line": line,
                            "ttl": ttl,
                            "proxyStatus": False,
                            "specifyProxyStatus": False,
                        },
                    })
                    existing.add(new_name.lower().lstrip("*."))
                    added.append(new_name)
                if not added:
                    step["items"].append({"ok": True,
                                          "text": "任务「%s」已有 %s，无需新增" % (tname, new_name)})
                    continue
                client.ddns_save(task)
                note = "（该任务无默认线路记录，已按非默认线路域名生成）" if item.get("non_default") else ""
                step["items"].append({"ok": True,
                                      "text": "任务「%s」已新增 1 条记录（A · 内容 %s · TTL %s）：%s%s" % (
                                          tname, var_name, ttl, "、".join(added), note)})
            except Exception as exc:
                step["items"].append({"ok": False,
                                      "text": "任务「%s」处理失败：%s" % (tname, exc)})
        if step["items"]:
            step["ok"] = any(x["ok"] for x in step["items"])
    except Exception as exc:
        step["ok"] = False
        step["message"] = "动态域名处理失败：%s" % exc

    # 6. Web 服务子规则：前端地址追加 <一级前缀>.stun.<根域名>
    step = new_step("web", "Web 服务子规则追加 STUN 前端地址")
    if not stun_bases:
        step["message"] = "没有可用的动态域名根域名，已跳过（需先有 IPv4 动态域名记录）"
    else:
        try:
            rules = client.web_rules()
            if not rules:
                step["message"] = "Web 服务规则为空，已跳过"
            changed = 0
            for rule in rules:
                rkey = str(rule.get("RuleKey") or "")
                rname = str(rule.get("RuleName") or rkey)
                if not rkey or not rule.get("Enable", True):
                    continue
                try:
                    detail = client.web_rule_detail(rkey)
                    proxies = detail.get("ProxyList")
                    if not isinstance(proxies, list):
                        continue
                    pending = []
                    for sub in proxies:
                        if not isinstance(sub, dict) or not sub.get("Enable", True):
                            continue
                        domains = sub.get("Domains")
                        if not isinstance(domains, list):
                            continue
                        additions = web_front_domain_additions(domains, stun_bases)
                        lowered = [str(x).lower() for x in domains]
                        adds = [x for x in additions if x.lower() not in lowered]
                        if not adds:
                            continue
                        pending.append((sub, adds))
                    if not pending:
                        step["items"].append({"ok": True,
                                              "text": "规则「%s」无需修改" % rname})
                        continue
                    for sub, adds in pending:
                        key = str(sub.get("Key") or "")
                        target = None
                        for cur in detail.get("ProxyList") or []:
                            if key and str(cur.get("Key") or "") == key:
                                target = cur
                                break
                        if target is None:
                            continue
                        target.setdefault("Domains", []).extend(adds)
                        label = str(target.get("Remark") or key or "未命名")
                        step["items"].append({"ok": True,
                                              "text": "规则「%s」子规则「%s」前端地址已追加：%s" % (
                                                  rname, label, "、".join(adds))})
                    client.web_rule_save(detail)
                    changed += 1
                except Exception as exc:
                    step["items"].append({"ok": False,
                                          "text": "规则「%s」处理失败：%s" % (rname, exc)})
            if changed:
                step["message"] = "已更新 %d 条 Web 服务规则" % changed
            if step["items"]:
                step["ok"] = any(x["ok"] for x in step["items"])
        except Exception as exc:
            step["ok"] = False
            step["message"] = "Web 服务子规则处理失败：%s" % exc

    return {"ok": all(s["ok"] for s in steps), "steps": steps, "variable": var_name,
            "stun_rules": created_ports, "backup": backup_info}


def apply_site_order(groups, settings):
    """按前端拖动保存的顺序重排分组与组内条目，未记录的条目保持默认顺序。"""
    order = settings.get("site_order") or {}
    if not isinstance(order, dict):
        return groups
    g_rank = {}
    for i, k in enumerate(order.get("groups") or []):
        if isinstance(k, str) and k and k not in g_rank:
            g_rank[k] = i
    items_order = order.get("items") or {}
    if not isinstance(items_order, dict):
        items_order = {}
    big = len(g_rank) + 1000

    for g in groups:
        keys = items_order.get(g.get("key") or "") or []
        if not isinstance(keys, list) or not keys or not g.get("items"):
            continue
        pos = {}
        for i, k in enumerate(keys):
            if isinstance(k, str) and k and k not in pos:
                pos[k] = i
        n = len(pos)
        origin = list(enumerate(g["items"]))
        origin.sort(key=lambda p: (pos.get(p[1].get("key"), n + p[0]), p[0]))
        g["items"] = [it for _, it in origin]

    if g_rank:
        ordered = list(enumerate(groups))
        ordered.sort(key=lambda p: (g_rank.get(p[1].get("key") or "", big + p[0]), p[0]))
        groups = [g for _, g in ordered]
    return groups


def sites_view(web_rules, stun_rules, settings, ddns_domains=None):
    """动态域名 IPv4·默认线路的泛域名 -> Web 服务子规则域名 -> 拼 STUN 动态端口。"""
    default_scheme = (settings.get("site_scheme") or "auto").lower()
    overrides = settings.get("site_overrides") or {}

    bases = ddns_bases(ddns_domains)
    derived = False
    if not bases:
        bases = derive_v4_bases(web_rules)
        derived = bool(bases)

    candidates = public_stun_candidates(stun_rules)
    first_stun = candidates[0] if candidates else None

    groups = []
    for rule in web_rules:
        if not rule.get("Enable"):
            continue
        items = []
        group_hits = []
        for sub in (rule.get("ProxyList") or []):
            if not sub.get("Enable"):
                continue
            domains = _rule_domains(sub)
            matched_domains = [d for d in domains if domain_under(d, bases)]
            if not matched_domains:
                continue
            own_ports, fb_ports = sub_ports(rule, sub)
            hits = match_stun_rules(fb_ports, stun_rules) or match_stun_rules(own_ports, stun_rules)
            matched_by = "listen" if hits else ""
            if not hits and first_stun:
                hits = [first_stun[0]]
                matched_by = "fallback"
            picked = []
            for st in hits:
                ip, port = split_addr((st.get("PublicAddr") or "").strip())
                if port and "." in ip:
                    picked.append((st, ip, port))
            for st, ip, port in picked:
                if st.get("Key") and all(st.get("Key") != x.get("Key") for x in group_hits):
                    group_hits.append(st)
            name = (sub.get("Remark") or "").strip() or (sub.get("Name") or "").strip()
            if not name:
                name = matched_domains[0].split(".")[0]
            skey = sub.get("Key") or ""
            ov = overrides.get(skey) or {}
            links = []
            for st, ip, port in picked:
                for d in matched_domains:
                    scheme = ov.get("scheme") or default_scheme
                    if scheme == "auto":
                        scheme = "https" if (rule.get("EnableTLS") or str(rule.get("ListenPort")) == "443") else "http"
                    url = compose_url(d, port, scheme, settings)
                    if not url:
                        continue
                    links.append({
                        "url": url,
                        "domain": d,
                        "ip": ip,
                        "port": port,
                        "scheme": scheme,
                        "stun_key": st.get("Key") or "",
                        "stun_name": st.get("Name") or "",
                        "public_addr": (st.get("PublicAddr") or "").strip(),
                    })
            items.append({
                "key": skey,
                "name": name,
                "domains": matched_domains,
                "all_domains": domains,
                "locations": sub.get("Locations") or [],
                "links": links,
                "matched_by": matched_by,
                "has_port": bool(links),
                "primary": links[0]["url"] if links else "",
            })
        if not items:
            continue
        items.sort(key=lambda x: (not x["has_port"], x["name"]))
        groups.append({
            "key": rule.get("RuleKey") or "",
            "name": (rule.get("RuleName") or "").strip(),
            "network": str(rule.get("Network") or ""),
            "listen": (("%s:" % rule.get("ListenIP")) if rule.get("ListenIP") else ":") + str(rule.get("ListenPort") or ""),
            "listen_port": str(rule.get("ListenPort") or ""),
            "tls": bool(rule.get("EnableTLS")),
            "bases": bases,
            "derived": derived,
            "stun": [{"key": r.get("Key") or "", "name": r.get("Name") or "",
                      "public_addr": (r.get("PublicAddr") or "").strip()} for r in group_hits],
            "items": items,
            "link_count": sum(len(i["links"]) for i in items),
        })
    groups.sort(key=lambda g: (-g["link_count"], g["name"]))
    return apply_site_order(groups, settings)


def rule_view(rule, stats, settings):
    key = rule.get("Key") or ""
    name = rule.get("Name") or ""
    stype = rule.get("StunType") or ""
    enabled = bool(rule.get("Enable"))
    public_addr = (rule.get("PublicAddr") or "").strip()
    ip, port = split_addr(public_addr)
    local_port = rule.get("StunLocalPort") or rule.get("ListenPort") or ""
    stat = (stats or {}).get(key) or {}
    history = rule.get("PublicAddrHistroy") or []
    changed_at = ""
    if isinstance(history, list) and history:
        last = history[-1]
        if isinstance(last, dict):
            changed_at = last.get("Time") or last.get("time") or ""
    return {
        "key": key,
        "name": name,
        "type": stype,
        "enable": enabled,
        "public_addr": public_addr,
        "public_ip": ip,
        "public_port": port,
        "local_port": str(local_port or ""),
        "local_addr": rule.get("StunLocalAddr") or "",
        "targets": rule.get("TargetAddrList") or [],
        "online": bool(enabled and public_addr),
        "traffic_in": stat.get("TrafficIn", 0),
        "traffic_out": stat.get("TrafficOut", 0),
        "connections": stat.get("TCPCurrentConnections", 0) + stat.get("UDPCurrentConnections", 0),
        "changed_at": changed_at,
        "log_count": len(rule.get("LastLogs") or []),
    }



def ensure_coraza_instance(client, name):
    """按名称复用或新建 CorazaWAF 实例，并确保实例已启用可选。"""
    instances = client.coraza_instances()
    inst = next((x for x in instances if str(x.get("Name") or "").strip() == name), None)
    created = False
    if not inst:
        try:
            client.coraza_instance_create(name)
        except LuckyError as exc:
            if "Conflict" not in str(exc) and "已存在" not in str(exc):
                raise
        instances = client.coraza_instances()
        inst = next((x for x in instances if str(x.get("Name") or "").strip() == name), None)
        created = True
    if not inst:
        raise LuckyError("实例已提交保存，但未在 CorazaWAF 列表中读取到「%s」" % name, "api")
    key = str(inst.get("Key") or "").strip()
    if not key:
        raise LuckyError("CorazaWAF 实例缺少 Key", "api")
    detail = client.coraza_instance_detail(key)
    if detail.get("Enable") is not True:
        detail["Enable"] = True
        client.coraza_instance_save(detail)
    return {"key": key, "name": name, "created": created}


def save_named_backup(client, backup_dir, prefix):
    """下载 Lucky 配置备份，并按「前缀+日期」重命名保存。"""
    os.makedirs(backup_dir, exist_ok=True)
    _, blob = client.backup_config()
    if not blob:
        raise LuckyError("Lucky 返回的备份内容为空", "api")
    base = prefix + time.strftime("%Y-%m-%d")
    name = base + ".zip"
    seq = 2
    while os.path.exists(os.path.join(backup_dir, name)):
        name = "%s_%d.zip" % (base, seq)
        seq += 1
    with open(os.path.join(backup_dir, name), "wb") as fp:
        fp.write(blob)
    return {"name": name, "size": len(blob)}


WL_BACKUP_RE = re.compile(
    r"^" + re.escape(WHITELIST_BACKUP_PREFIX) + r"(\d{4}-\d{2}-\d{2})(?:_\d+)?\.zip$"
)


def whitelist_backup_files(backup_dir):
    """列出「白名单全局设置前备份+日期」备份，按修改时间倒序。"""
    if not os.path.isdir(backup_dir):
        return []
    items = []
    for name in os.listdir(backup_dir):
        m = WL_BACKUP_RE.match(name)
        if not m:
            continue
        path = os.path.join(backup_dir, name)
        if not os.path.isfile(path):
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        items.append({
            "name": name,
            "date": m.group(1),
            "size": st.st_size,
            "mtime": int(st.st_mtime),
        })
    items.sort(key=lambda x: (x["mtime"], x["name"]), reverse=True)
    return items


def _recycle_dir():
    return os.path.join(DATA_DIR, "recycle")


def purge_expired_recycle(days=RECYCLE_RETENTION_DAYS):
    """清理回收站中超过保留期的备份文件。"""
    folder = _recycle_dir()
    if not os.path.isdir(folder):
        return 0
    cutoff = time.time() - max(1, int(days)) * 86400
    removed = 0
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or not name.lower().endswith(".zip"):
            continue
        try:
            if os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError as exc:
            log("清理回收站文件失败（%s）：%s" % (name, exc))
    return removed


def start_recycle_cleaner(interval=6 * 3600):
    """后台定时清理回收站，保证备份在保留期后被清除。"""
    def loop():
        while True:
            time.sleep(interval)
            try:
                removed = purge_expired_recycle()
                if removed:
                    log("回收站已清理过期备份 %d 个" % removed)
            except Exception as exc:
                log("回收站定时清理失败：%s" % exc)

    thread = threading.Thread(target=loop, name="recycle-cleaner", daemon=True)
    thread.start()
    return thread


def move_backup_to_recycle(name, backup_dir):
    """把备份包移入应用回收站，保留 30 天后自动清理。"""
    name = os.path.basename(str(name or "").strip())
    if not WL_BACKUP_RE.match(name):
        raise LuckyError("备份文件名不合法", "config")
    src = os.path.realpath(os.path.join(backup_dir, name))
    root = os.path.realpath(backup_dir)
    if not src.startswith(root + os.sep) or not os.path.isfile(src):
        raise LuckyError("备份文件不存在或路径不合法", "config")
    folder = _recycle_dir()
    os.makedirs(folder, exist_ok=True)
    purge_expired_recycle()
    base, ext = os.path.splitext(name)
    dest_name = name
    seq = 2
    while os.path.exists(os.path.join(folder, dest_name)):
        dest_name = "%s_%d%s" % (base, seq, ext)
        seq += 1
    dest = os.path.join(folder, dest_name)
    os.replace(src, dest)
    try:
        os.utime(dest, None)
    except OSError:
        pass
    expire_at = int(time.time() + RECYCLE_RETENTION_DAYS * 86400)
    return {
        "name": name,
        "recycle_name": dest_name,
        "retention_days": RECYCLE_RETENTION_DAYS,
        "expire_at": expire_at,
    }


def ensure_whitelist_rule(client):
    """读取 IP 过滤白名单规则，不存在时创建。"""
    try:
        return client.ipfilter_rule("whitelist")
    except LuckyError:
        pass
    resp = client._authed_get("/api/ipfliter/listlite")
    names = []
    if isinstance(resp, dict):
        for item in (resp.get("list") or []):
            names.append(str(item.get("Key") or "").strip().lower())
            names.append(str(item.get("Name") or "").strip().lower())
    if "whitelist" in names:
        return client.ipfilter_rule("whitelist")
    client._authed_request("/api/ipfliter/list", method="POST",
                           payload={"Name": "whitelist", "Action": 0})
    return client.ipfilter_rule("whitelist")


def ensure_lan_whitelist(client, nets=None):
    """在 IP 过滤 / 白名单中创建文本型子规则「局域网放行」，填入本机局域网网段。

    nets 为 None 时自动识别网段；传入列表时按用户勾选的网段写入（空列表表示跳过）。
    """
    auto = nets is None
    if auto:
        diag = {}
        nets = lucky_lan_networks(client, diag)
        if not nets:
            names = diag.get("interfaces") or []
            hint = ("（Lucky 返回网卡：%s，均未取到内网 IPv4 地址）" % "、".join(names)) if names else "（Lucky 未返回任何网卡信息）"
            raise LuckyError("未读取到局域网 IPv4 网段%s" % hint, "api")
        messages = ["已识别局域网网段：%s" % "、".join(nets)]
    else:
        nets = normalize_lan_networks(nets)
        if not nets:
            return [], ["未勾选任何局域网网段，已跳过局域网放行"]
        messages = ["已按勾选写入局域网网段：%s" % "、".join(nets)]
    rule = ensure_whitelist_rule(client)
    exists = next((s for s in (rule.get("SubRuleList") or [])
                   if str(s.get("Remark") or "").strip() == LAN_WHITELIST_REMARK), None)
    payload = {
        "Key": "", "Remark": LAN_WHITELIST_REMARK, "Enable": True,
        "Type": "txt", "LongTermValid": True, "ValidTimestamp": 0,
        "IPTextSets": "", "IPDBKeyWords": "", "AutoDeleteOnExpiry": False,
        "InvalidIPTextEntryCount": 0, "InvalidIPTextEntriesPreview": [],
        "IPInfoKeywordFilter": {
            "Source": "basic", "IncludeMode": "any", "IncludeKeywords": [],
            "ExcludeMode": "any", "ExcludeKeywords": [], "CaseSensitive": False,
        },
    }
    if exists:
        if str(exists.get("Type") or "") != "txt":
            raise LuckyError("已有同名子规则「%s」但类型不是文本，请在 Lucky 中手工确认" % LAN_WHITELIST_REMARK, "api")
        current = [line.strip() for line in str(exists.get("IPTextSets") or "").splitlines()]
        current = [line for line in current if line]
        if auto:
            missing = [net for net in nets if net not in current]
            if not missing:
                messages.append("已存在子规则「%s」，网段已包含，无需重复添加" % LAN_WHITELIST_REMARK)
                return nets, messages
            client.ipfilter_del_subrule("whitelist", str(exists.get("Key") or ""))
            payload["IPTextSets"] = "\n".join(current + missing)
            client.ipfilter_add_subrule("whitelist", payload)
            messages.append("已更新子规则「%s」IP 列表，补充：%s" % (LAN_WHITELIST_REMARK, "、".join(missing)))
            return nets, messages
        if current == nets:
            messages.append("已存在子规则「%s」，IP 列表与勾选一致，无需更新" % LAN_WHITELIST_REMARK)
            return nets, messages
        added = [net for net in nets if net not in current]
        removed = [net for net in current if net not in nets]
        client.ipfilter_del_subrule("whitelist", str(exists.get("Key") or ""))
        payload["IPTextSets"] = "\n".join(nets)
        client.ipfilter_add_subrule("whitelist", payload)
        changes = []
        if added:
            changes.append("新增：%s" % "、".join(added))
        if removed:
            changes.append("移除：%s" % "、".join(removed))
        messages.append("已按勾选更新子规则「%s」IP 列表（%s）"
                        % (LAN_WHITELIST_REMARK, "；".join(changes) if changes else "内容已刷新"))
        return nets, messages

    payload["IPTextSets"] = "\n".join(nets)
    client.ipfilter_add_subrule("whitelist", payload)
    saved = client.ipfilter_rule("whitelist")
    ok = any(str(s.get("Remark") or "").strip() == LAN_WHITELIST_REMARK
             and str(s.get("Type") or "") == "txt"
             and str(s.get("IPTextSets") or "").strip() for s in (saved.get("SubRuleList") or []))
    if not ok:
        raise LuckyError("子规则已提交，但 Lucky 未保存 IP 列表", "api")
    messages.append("已新增子规则「%s」（类型：文本）" % LAN_WHITELIST_REMARK)
    messages.append("IP 列表：%s" % "、".join(nets))
    return nets, messages


def oneclick_geocn_whitelist(client, lan_nets=None):
    """注册 GeoCN 地址库 -> 由 Lucky 下载最新库 -> 省份白名单 -> 局域网放行 -> 每日更新任务。"""
    steps = []

    def new_step(sid, title):
        step = {"id": sid, "title": title, "ok": True, "message": "", "items": []}
        steps.append(step)
        return step

    result = {"ok": False, "steps": steps, "province": "省级地区", "ipdb_key": ""}

    # 1. 读取动态域名当前解析值，作为更新源的测试 IP
    step = new_step("ddns", "读取动态域名当前解析值")
    v4, v6 = ddns_current_ips(client)
    if v4 or v6:
        shown = []
        if v4:
            shown.append("IPv4 " + mask_ip(v4))
        if v6:
            shown.append("IPv6 " + mask_ip(v6))
        step["items"].append({"ok": True, "text": "已读取解析值：" + "、".join(shown)})
    else:
        step["items"].append({"ok": True, "text": "未读到动态域名解析值，稍后使用公共测试 IP"})

    # 2. 注册 IP 地址库「geocn」
    step = new_step("ipdb", "添加 IP 地址库「geocn」")
    key = ""
    lib_ready = False
    try:
        items = client.ipdb_items()
        exists = next((it for it in items
                       if str(it.get("Remark") or "").strip().lower() == GEO_IPDB_REMARK), None)
        if exists:
            key = str(exists.get("Key") or "")
        files = [str(x.get("path") or x.get("Path") or x) if isinstance(x, dict) else str(x)
                 for x in client.ipdb_valid_files(key)]
        db_file = ""
        if exists:
            current = str(exists.get("FilePath") or "").strip()
            current_size = _size_to_bytes(exists.get("Size"))
            lib_ready = bool(exists.get("Ready")) and current_size >= 1024 * 1024
            if current and (current in files or current_size >= 1024 * 1024):
                db_file = current

        def pick_geo_file(candidates):
            for item in candidates:
                if item.lower() == GEO_IPDB_FILE.lower():
                    return item
                if item.replace("\\", "/").rsplit("/", 1)[-1].lower() == "geocn.mmdb":
                    return item
            return ""

        if not db_file:
            db_file = pick_geo_file(files)

        uploaded_ok = False
        if not db_file:
            last_error = None
            for attempt in range(3):
                try:
                    uploaded = client.ipdb_upload(GEO_IPDB_FILE.replace("\\", "/").rsplit("/", 1)[-1] or "GeoCN.mmdb", GEO_BOOT_MMDB)
                    file_path = str(uploaded.get("file") or "").strip()
                    if not file_path:
                        raise LuckyError("上传成功但未返回地址库文件路径", "api")
                    db_file = file_path
                    uploaded_ok = True
                    break
                except LuckyError as exc:
                    last_error = exc
                    if "FileAlreadyExists" in str(exc) or "already exists" in str(exc).lower():
                        candidates = []
                        for it in items:
                            try:
                                candidates.extend(client.ipdb_valid_files(str(it.get("Key") or "")))
                            except Exception:
                                pass
                        db_file = pick_geo_file([str(x) for x in candidates]) or GEO_IPDB_FILE
                        uploaded_ok = True
                        break
                    if attempt < 2:
                        time.sleep(1.5)
            if not uploaded_ok:
                raise last_error or LuckyError("上传地址库失败", "api")
            step["items"].append({"ok": True, "text": "已注册地址库文件（由 Lucky 自动下载完整库）"})
        else:
            step["items"].append({"ok": True, "text": "Lucky 中已存在 GeoCN 地址库文件，直接复用"})
        if uploaded_ok and exists:
            step["items"][-1]["text"] = "已复用 Lucky 中已有的 GeoCN 地址库文件"

        if exists:
            payload = dict(exists)
            payload.update({
                "Remark": GEO_IPDB_REMARK, "Enable": True, "Format": "geocn",
                "FilePath": db_file, "SupportTypes": 3, "BufferType": 0, "DBParam1": "",
                "UpdateFilePolicy": {"naming": "versioned", "retention": "previous"},
            })
            client.ipdb_item_update(payload)
            step["items"].append({"ok": True, "text": "地址库「geocn」已存在，已指向 GeoCN 地址库文件"})
        else:
            payload = {
                "Key": "", "Remark": GEO_IPDB_REMARK, "Enable": True, "Format": "geocn",
                "FilePath": db_file, "SupportTypes": 3, "Ready": False,
                "BufferType": 0, "DBParam1": "",
                "UpdateFilePolicy": {"naming": "versioned", "retention": "previous"},
            }
            created = client.ipdb_item_create(payload)
            key = str(created.get("key") or "").strip()
            if not key:
                for it in client.ipdb_items():
                    if str(it.get("Remark") or "").strip().lower() == GEO_IPDB_REMARK:
                        key = str(it.get("Key") or "")
                        break
            step["items"].append({"ok": True, "text": "已创建地址库「geocn」（类型 geocn）"})
        if not key:
            raise LuckyError("地址库已保存，但未读取到 Key", "api")
        try:
            client.ipdb_update_policy(key, "versioned", "previous")
        except LuckyError as exc:
            log("保存地址库文件策略失败：%s" % exc)
        result["ipdb_key"] = key
    except Exception as exc:
        step["ok"] = False
        step["message"] = "添加 IP 地址库失败：%s" % exc
        result["error"] = str(exc)
        return result

    # 3. 读取当前公网出口所在的省级地区
    step = new_step("province", "读取当前公网出口归属地")
    province = ""
    try:
        province, ip, city = fetch_public_province()
        step["items"].append({"ok": True, "text": "已识别省级地区：%s" % province})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "获取省级地区失败：%s" % exc

    # 4. 保存更新源：GitHub latest + 动态域名当前解析值作为测试 IP
    step = new_step("source", "配置地址库自动更新源")
    try:
        state = client.ipdb_update_source(key)
        revision = int(state.get("revision") or 1)
        options = dict(state.get("options") or {})
        test_ips = []
        if v4:
            entry = {"ip": v4}
            if province:
                entry["contains"] = province
            test_ips.append(entry)
        else:
            test_ips.append({"ip": "223.5.5.5"})
        # Lucky 的更新校验要求 IPv4 与 IPv6 同时存在
        test_ips.append({"ip": v6 or "240e:3b0:3020::1"})
        options.update({
            "riskAcknowledged": True,
            "targetKey": key,
            "url": GEO_MMDB_URL,
            "strategy": "sha256",
            "archivePath": "",
            "testIPs": test_ips,
            "timeoutSeconds": 600,
            "reserveMiB": 32,
            "maxDownloadMiB": 1024,
            "network": {"proxyMode": "direct", "insecureTls": False},
        })
        client.ipdb_update_source_save(key, options, revision)
        shown = "、".join(mask_ip(x["ip"]) for x in test_ips)
        step["items"].append({"ok": True, "text": "更新源已指向 GitHub latest 发布地址"})
        if v4 or v6:
            step["items"].append({"ok": True, "text": "测试 IP 使用动态域名当前解析值：%s" % shown})
        else:
            step["items"].append({"ok": True, "text": "未读取到动态域名解析值，暂用公共测试 IP：%s" % shown})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "保存更新源失败：%s" % exc

    # 5. 由 Lucky 下载完整地址库，并校验文件大小
    step = new_step("download", "由 Lucky 下载最新 GeoCN 地址库")
    try:
        if lib_ready:
            step["items"].append({"ok": True, "text": "地址库已是完整文件，无需重复下载"})
        else:
            client.ipdb_update(key)
            ok, size = wait_ipdb_downloaded(client, key)
            if not ok:
                raise LuckyError("地址库下载未完成或文件仍为空库（%s）" % (size or "未知大小"), "api")
            step["items"].append({"ok": True, "text": "已下载并启用完整地址库（%s）" % size})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "下载地址库失败：%s" % exc

    # 6. 白名单新增省级放行子规则
    step = new_step("whitelist", "IP 过滤 / 白名单新增省级放行")
    if province:
        try:
            rule = ensure_whitelist_rule(client)
            subs = rule.get("SubRuleList") or []
            exists = False
            for sub in subs:
                kw = ((sub.get("IPInfoKeywordFilter") or {}).get("IncludeKeywords") or [])
                if (str(sub.get("Remark") or "").strip() == province + "IP放行"
                        or province in [str(k).strip() for k in kw]):
                    exists = True
                    break
            if exists:
                step["items"].append({"ok": True,
                                      "text": "白名单已存在「省级地区IP放行」，无需重复添加"})
            else:
                subrule = {
                    "Key": "", "Remark": province + "IP放行", "Enable": True,
                    "Type": "ip_info_keyword", "LongTermValid": True, "ValidTimestamp": 0,
                    "IPTextSets": "", "IPDBKeyWords": "", "AutoDeleteOnExpiry": False,
                    "InvalidIPTextEntryCount": 0, "InvalidIPTextEntriesPreview": [],
                    "IPInfoKeywordFilter": {
                        "Source": "basic", "IncludeMode": "any",
                        "IncludeKeywords": [province], "ExcludeMode": "any",
                        "ExcludeKeywords": [], "CaseSensitive": False,
                    },
                }
                client.ipfilter_add_subrule("whitelist", subrule)
                step["items"].append({"ok": True,
                                      "text": "已新增白名单子规则「省级地区IP放行」（任意包含）"})
        except Exception as exc:
            step["ok"] = False
            step["message"] = "新增白名单子规则失败：%s" % exc
    else:
        step["ok"] = False
        step["message"] = "未取得省级地区，已跳过白名单配置"

    # 7. 白名单新增局域网放行子规则（文本类型，按勾选写入局域网网段）
    step = new_step("lan_whitelist", "IP 过滤 / 白名单新增局域网放行")
    try:
        nets, messages = ensure_lan_whitelist(client, lan_nets)
        for text in messages:
            step["items"].append({"ok": True, "text": text})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "新增局域网放行子规则失败：%s" % exc

    # 8. 计划任务：每天 00:00:00 更新 IP 地址库
    step = new_step("cron", "创建计划任务「%s」" % GEO_CRON_NAME)
    try:
        jobs = client.cron_list()
        existing = next((j for j in jobs if str(j.get("Name") or "").strip() == GEO_CRON_NAME), None)

        def has_update_job(task):
            for sub in (task.get("Jobs") or []):
                if sub.get("Type") == "ipdb_update" and sub.get("Options"):
                    return True
            return False

        if existing:
            if has_update_job(existing):
                step["items"].append({"ok": True, "text": "计划任务已存在，无需重复创建"})
            else:
                raise LuckyError("已存在同名计划任务，但其中没有有效的「更新 IP 地址库」子任务，请在 Lucky 中删除后重试", "api")
        else:
            update_opts = {"sourceMode": "instance", "targetKey": key}
            job = {
                "Key": "", "Name": GEO_CRON_NAME, "Enable": True, "OtherKey": "",
                "Type": 1, "TypeParams": "", "GroupKey": "",
                "ExecSecond": 0, "ExecMinute": 0, "ExecHour": 0,
                "Jobs": [{
                    "Type": "ipdb_update",
                    "Options": {"IPDBUpdate": update_opts},
                    "Remark": GEO_CRON_NAME,
                }],
                "Parallel": True,
            }
            client.cron_create(job)
            saved = next((j for j in client.cron_list()
                          if str(j.get("Name") or "").strip() == GEO_CRON_NAME), None)
            if not saved or not has_update_job(saved):
                raise LuckyError("计划任务已创建，但 Lucky 未保存「更新 IP 地址库」子任务参数，当前版本可能不支持该功能", "api")
            step["items"].append({"ok": True, "text": "已创建每天 00:00:00 执行的地址库更新任务"})
            step["items"].append({"ok": True, "text": "子任务：更新 IP 地址库 → 跟随所选实例"})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "创建计划任务失败：%s" % exc

    # 8. 安全中心 / CorazaWAF：新增并启用实例
    step = new_step("coraza", "CorazaWAF 新增实例「%s」" % WAF_INSTANCE_NAME)
    try:
        waf = ensure_coraza_instance(client, WAF_INSTANCE_NAME)
        result["waf_instance"] = waf
        if waf.get("created"):
            step["items"].append({"ok": True, "text": "已新增 CorazaWAF 实例并保存"})
        else:
            step["items"].append({"ok": True, "text": "CorazaWAF 实例已存在，直接复用"})
        step["items"].append({"ok": True, "text": "实例已启用，可在 Web 服务安全设置中选择"})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "配置 CorazaWAF 实例失败：%s" % exc

    result["ok"] = all(x.get("ok") for x in steps)
    return result


def oneclick_apply_whitelist_global(client, backup_dir):
    """备份 Lucky 配置后，把白名单与 CorazaWAF 应用到全部 Web 服务规则。"""
    steps = []

    def new_step(sid, title):
        step = {"id": sid, "title": title, "ok": True, "message": "", "items": []}
        steps.append(step)
        return step

    result = {"ok": False, "steps": steps, "backup": {}}

    # 1. 先备份，失败则不做任何修改
    step = new_step("backup", "生成全局设置前备份")
    try:
        backup = save_named_backup(client, backup_dir, "白名单全局设置前备份")
        result["backup"] = backup
        step["items"].append({"ok": True, "text": "已生成「%s」" % backup["name"]})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "生成备份失败，已停止后续修改：%s" % exc
        result["error"] = str(exc)
        return result

    # 2. 读取并校验 CorazaWAF 实例
    step = new_step("waf", "读取 CorazaWAF 实例「%s」" % WAF_INSTANCE_NAME)
    waf_key = ""
    try:
        instances = client.coraza_instances()
        inst = next((x for x in instances
                     if str(x.get("Name") or "").strip() == WAF_INSTANCE_NAME), None)
        if not inst:
            raise LuckyError("未找到「%s」实例，请先执行一键配置白名单" % WAF_INSTANCE_NAME, "config")
        waf_key = str(inst.get("Key") or "").strip()
        if not waf_key:
            raise LuckyError("CorazaWAF 实例缺少 Key", "api")
        if inst.get("Enable") is not True:
            detail = client.coraza_instance_detail(waf_key)
            detail["Enable"] = True
            client.coraza_instance_save(detail)
        step["items"].append({"ok": True, "text": "实例已就绪，将绑定到 Web 服务规则"})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "读取 CorazaWAF 实例失败：%s" % exc
        result["error"] = str(exc)
        return result

    # 3. 读取 Web 服务规则
    step = new_step("rules", "读取 Web 服务规则")
    try:
        rules = client.web_rules()
        if not rules:
            raise LuckyError("Lucky 中还没有 Web 服务规则", "config")
        step["items"].append({"ok": True, "text": "共读取到 %d 条主规则" % len(rules)})
    except Exception as exc:
        step["ok"] = False
        step["message"] = "读取 Web 服务规则失败：%s" % exc
        result["error"] = str(exc)
        return result

    # 4. 主规则与所有子规则：过滤规则白名单 + CorazaWAF 实例
    step = new_step("apply", "应用白名单与 CorazaWAF 到所有子规则")
    applied_rules = 0
    applied_subs = 0
    failures = []
    for item in rules:
        key = str(item.get("RuleKey") or "").strip()
        name = str(item.get("RuleName") or key or "未命名规则").strip()
        try:
            detail = client.web_rule_detail(key)
            detail["IPFilterRule"] = "whitelist"
            detail["CorazaWAFInstance"] = waf_key
            subs = detail.get("ProxyList") or []
            for sub in subs:
                sub["SafeIPMode"] = "whitelist"
                sub["CorazaWAFInstance"] = waf_key
            client.web_rule_save(detail)
            applied_rules += 1
            applied_subs += len(subs)
        except Exception as exc:
            failures.append("%s：%s" % (name, exc))
    if applied_rules:
        step["items"].append({
            "ok": True,
            "text": "已保存 %d 条主规则、%d 条子规则（过滤规则=白名单，CorazaWAF=%s）"
                    % (applied_rules, applied_subs, WAF_INSTANCE_NAME),
        })
    if failures:
        step["ok"] = False
        step["message"] = "有 %d 条规则保存失败：%s" % (len(failures), "；".join(failures[:3]))

    result["ok"] = all(x.get("ok") for x in steps)
    result["applied_rules"] = applied_rules
    result["applied_subs"] = applied_subs
    return result
class Handler(BaseHTTPRequestHandler):
    server_version = "StunLink/" + APP_VERSION
    protocol_version = "HTTP/1.1"

    # ---------- 工具 ----------
    def log_message(self, fmt, *args):
        return

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _client_ip(self):
        fwd = self.headers.get("X-Forwarded-For")
        if fwd:
            return fwd.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "-"

    def _token(self):
        tok = self.headers.get("X-Unlock-Token") or ""
        if not tok:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                tok = auth[7:].strip()
        if not tok:
            # LuCI 内嵌反代（uhttpd CGI）只透传标准头，不传 X-Unlock-Token，
            # 内嵌模式因此额外支持 Cookie 携带解锁令牌。
            for part in (self.headers.get("Cookie") or "").split(";"):
                name, _, value = part.strip().partition("=")
                if name.strip() == "stunlink_token" and value.strip():
                    tok = urllib.parse.unquote(value.strip())
                    break
        return tok

    def _need_auth(self):
        # unlock 为 "" 表示用户主动选择“不设置密码”，此时直接放行。
        if STORE is not None and STORE.data.get("unlock") == "":
            return True
        if SESS.valid(self._token()):
            return True
        self._send(401, {"error": "locked", "message": "未解锁，请输入访问密码"})
        return False

    def _gateway_admin_denied(self, path):
        """统一网关会转发 X-Trim-Isadmin；非管理员拒绝访问业务接口。"""
        if path == "/api/health":
            return False
        value = self.headers.get("X-Trim-Isadmin")
        return value is not None and value.strip().lower() != "true"

    def _path(self):
        raw = urllib.parse.urlparse(self.path)
        path = raw.path
        prefix = "/app/stunlink"
        if path.startswith(prefix):
            path = path[len(prefix):] or "/"
        return path, urllib.parse.parse_qs(raw.query)

    # ---------- 路由 ----------
    def do_GET(self):
        try:
            path, query = self._path()
            if path == "/lucky" or path.startswith("/lucky/"):
                return self.proxy_lucky(path, query)
            if path.startswith("/api/"):
                return self.handle_api_get(path, query)
            return self.serve_static(path)
        except BrokenPipeError:
            pass
        except Exception as exc:
            log("GET %s 出错：%s\n%s" % (self.path, exc, traceback.format_exc()))
            self._send(500, {"error": "server_error", "message": "服务内部错误：%s" % exc})

    def do_POST(self):
        try:
            path, query = self._path()
            if path == "/lucky" or path.startswith("/lucky/"):
                return self.proxy_lucky(path, query)
            if path.startswith("/api/"):
                return self.handle_api_post(path, query)
            return self._send(404, {"error": "not_found"})
        except BrokenPipeError:
            pass
        except Exception as exc:
            log("POST %s 出错：%s\n%s" % (self.path, exc, traceback.format_exc()))
            self._send(500, {"error": "server_error", "message": "服务内部错误：%s" % exc})

    def do_PUT(self):
        return self.do_POST()

    def do_DELETE(self):
        return self.do_POST()

    # ---------- Lucky 后台反向代理（经飞牛网关访问，不暴露局域网地址） ----------
    def _cookie_value(self, name):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            if key.strip() == name:
                return value.strip()
        return ""

    def proxy_lucky(self, path, query):
        token = (query.get("stunlink_token") or [""])[0]
        cookie_token = self._cookie_value("stunlink_lucky")
        if token and SESS.valid(token):
            clean_query = {k: v for k, v in query.items() if k != "stunlink_token"}
            suffix = ""
            if clean_query:
                suffix = "?" + urllib.parse.urlencode(clean_query, doseq=True)
            secure = (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"
            cookie = ("stunlink_lucky=%s; Path=/; HttpOnly; SameSite=Lax%s"
                      % (token, "; Secure" if secure else ""))
            public = self.path.split("?")[0]
            self.send_response(302)
            self.send_header("Location", public + suffix)
            self.send_header("Set-Cookie", cookie)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not (cookie_token and SESS.valid(cookie_token)):
            body = ("<!doctype html><meta charset='utf-8'><title>需要解锁</title>"
                    "<div style='font-family:system-ui;padding:40px;line-height:1.8'>"
                    "请先打开「Lucky STUN 助手」并输入访问密码，再从首页点击「打开后台」。</div>")
            raw = body.encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        setting = str(STORE.data["settings"].get("lucky_url") or "").strip()
        if not setting:
            return self._send(400, {"error": "unconfigured", "message": "尚未填写 Lucky 后台地址"})
        if not re.match(r"^https?://", setting, re.I):
            setting = "http://" + setting
        base = urllib.parse.urlsplit(setting)
        if not base.hostname:
            return self._send(400, {"error": "bad_url", "message": "Lucky 后台地址不正确"})
        tail = path[len("/lucky"):] or "/"
        if tail == "":
            tail = "/"
        base_path = base.path.rstrip("/")
        target_path = base_path + tail
        if not target_path.startswith("/"):
            target_path = "/" + target_path
        pairs = urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query, keep_blank_values=True)
        pairs = [(k, v) for k, v in pairs if k != "stunlink_token"]
        target_query = urllib.parse.urlencode(pairs, doseq=True)

        body = b""
        length = self.headers.get("Content-Length")
        if length:
            body = self.rfile.read(int(length))
        elif (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
            chunks = []
            while True:
                line = self.rfile.readline().strip()
                if not line:
                    break
                try:
                    size = int(line.split(b";")[0], 16)
                except ValueError:
                    break
                if size == 0:
                    self.rfile.readline()
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.read(2)
            body = b"".join(chunks)

        headers = {}
        skip_req = {"host", "content-length", "connection", "transfer-encoding",
                    "accept-encoding", "origin", "referer", "upgrade",
                    "proxy-connection", "te", "trailer"}
        for name, value in self.headers.items():
            if name.lower() in skip_req:
                continue
            headers[name] = value
        headers["User-Agent"] = self.headers.get("User-Agent") or ("StunLink/" + APP_VERSION)
        headers["Origin"] = "%s://%s" % (base.scheme, base.netloc)
        headers["Referer"] = "%s://%s%s" % (base.scheme, base.netloc, target_path)

        port = base.port or (443 if base.scheme == "https" else 80)
        if base.scheme == "https":
            conn = http.client.HTTPSConnection(
                base.hostname, port, timeout=180, context=ssl._create_unverified_context())
        else:
            conn = http.client.HTTPConnection(base.hostname, port, timeout=180)
        try:
            conn.request(self.command, target_path + (("?" + target_query) if target_query else ""),
                         body=body if body else None, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            status = resp.status
            resp_headers = resp.getheaders()
        except Exception as exc:
            log("Lucky 反向代理失败：%s" % exc)
            return self._send(502, {"error": "proxy_failed", "message": "无法连接 Lucky 后台：%s" % exc})
        finally:
            try:
                conn.close()
            except Exception:
                pass

        public_prefix = self.path.split("/lucky")[0] + "/lucky"
        skip = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                "te", "trailers", "transfer-encoding", "content-length"}
        self.send_response(status)
        for name, value in resp_headers:
            lower = name.lower()
            if lower in skip:
                continue
            if lower == "location":
                if value.startswith(base.scheme + "://" + base.netloc):
                    value = public_prefix + value[len(base.scheme + "://" + base.netloc):]
                elif value.startswith(base_path + "/") and base_path:
                    value = public_prefix + value[len(base_path):]
            elif lower == "set-cookie":
                value = re.sub(r"Path=/", "Path=" + public_prefix + "/", value, count=1, flags=re.I)
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    # ---------- 静态文件 ----------
    def serve_static(self, path):
        if path in ("/", "", "/index.html"):
            file_path = os.path.join(STATIC_DIR, "index.html")
            ctype = "text/html; charset=utf-8"
        else:
            rel = path.lstrip("/")
            file_path = os.path.normpath(os.path.join(STATIC_DIR, rel))
            if not file_path.startswith(os.path.abspath(STATIC_DIR)):
                return self._send(403, {"error": "forbidden"})
            ext = os.path.splitext(file_path)[1].lower()
            ctype = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".png": "image/png",
                ".svg": "image/svg+xml",
                ".ico": "image/x-icon",
                ".json": "application/json; charset=utf-8",
            }.get(ext, "application/octet-stream")
        if not os.path.isfile(file_path):
            return self._send(404, {"error": "not_found", "message": "页面不存在"})
        with open(file_path, "rb") as f:
            data = f.read()
        extra = {}
        if ctype.startswith("text/html"):
            extra["Cache-Control"] = "no-cache"
        self._send(200, data, ctype, extra)

    # ---------- API: GET ----------
    def handle_api_get(self, path, query):
        if self._gateway_admin_denied(path):
            return self._send(403, {"error": "forbidden", "message": "仅管理员可访问"})
        if path == "/api/health":
            return self._send(200, {"ok": True, "app": APP_NAME, "version": APP_VERSION})
        if path == "/api/bootstrap":
            unlock = STORE.data.get("unlock")
            initialized = unlock is not None
            has_password = bool(unlock)
            locked = has_password and not SESS.valid(self._token())
            return self._send(
                200,
                {
                    "app": APP_NAME,
                    "version": APP_VERSION,
                    "initialized": initialized,
                    "has_password": has_password,
                    "locked": locked,
                },
            )
        if path == "/api/wallpaper":
            try:
                wp = get_bing_wallpaper()
                return self._send(200, {
                    "ok": True,
                    "day": wp["day"],
                    "url": "api/wallpaper/image?v=%s" % wp["day"],
                    "copyright": wp["copyright"],
                })
            except Exception as exc:
                log("Bing 壁纸获取失败：%s" % exc)
                return self._send(200, {"ok": False, "message": "壁纸获取失败"})
        if path == "/api/wallpaper/image":
            try:
                wp = get_bing_wallpaper()
                return self._send(200, wp["image"], wp["ctype"])
            except Exception as exc:
                log("Bing 壁纸读取失败：%s" % exc)
                return self._send(502, {"error": "wallpaper_unavailable"})
        if path == "/api/uninstall/info":
            if not self._need_auth():
                return
            supported = uninstall_supported()
            size = dir_size(DATA_DIR) if supported else 0
            return self._send(200, {
                "ok": True,
                "supported": supported,
                "package": UNINSTALL_PACKAGE,
                "data_dir": DATA_DIR,
                "data_size": size,
            })

        if path == "/api/lan-networks":
            if not self._need_auth():
                return
            return self.api_lan_networks()
        if path == "/api/config":
            if not self._need_auth():
                return
            s = STORE.data["settings"]
            return self._send(
                200,
                {
                    "lucky_url": s.get("lucky_url") or "",
                    "lucky_user": s.get("lucky_user") or "",
                    "has_lucky_password": bool(s.get("lucky_pass_enc")),
                    "skip_tls_verify": bool(s.get("skip_tls_verify")),
                    "refresh_interval": int(s.get("refresh_interval") or 15),
                    "auto_refresh": bool(s.get("auto_refresh")),
                    "site_scheme": s.get("site_scheme") or "https",
                    "glass_alpha": float(s.get("glass_alpha", 0.5)),
                    "glass_blur": int(s.get("glass_blur", 10)),
                    "bg_blur": int(s.get("bg_blur", 0)),
                    "wallpaper_enabled": bool(s.get("wallpaper_enabled", True)),
                },
            )
        if path == "/api/stun":
            if not self._need_auth():
                return
            return self.api_stun()
        if path == "/api/sites":
            if not self._need_auth():
                return
            return self.api_sites()
        if path == "/api/backup/info":
            if not self._need_auth():
                return
            return self.api_backup_info()
        if path == "/api/backup/download":
            if not self._need_auth():
                return
            return self.api_backup_download(query)
        return self._send(404, {"error": "not_found"})

    # ---------- API: POST ----------
    def handle_api_post(self, path, query):
        if self._gateway_admin_denied(path):
            return self._send(403, {"error": "forbidden", "message": "仅管理员可访问"})
        body = self._json_body()

        if path == "/api/setup":
            if STORE.data.get("unlock") is not None:
                return self._send(400, {"error": "already_initialized", "message": "已初始化"})
            if body.get("skip"):
                # 用户选择不设置密码：写入空串表示“已初始化且免密码”。
                STORE.data["unlock"] = ""
                STORE.save()
                token = SESS.create()
                log("已跳过访问密码设置（免密码模式）")
                return self._send(200, {"ok": True, "token": token, "has_password": False})
            pwd = str(body.get("password") or "")
            err = check_password_strength(pwd)
            if err:
                return self._send(400, {"error": "weak_password", "message": err})
            STORE.data["unlock"] = hash_password(pwd)
            STORE.save()
            token = SESS.create()
            log("已设置应用访问密码")
            return self._send(200, {"ok": True, "token": token, "has_password": True})

        if path == "/api/unlock":
            unlock = STORE.data.get("unlock")
            if unlock is None:
                return self._send(400, {"error": "not_initialized", "message": "尚未设置访问密码"})
            if unlock == "":
                return self._send(200, {"ok": True, "token": SESS.create(), "has_password": False})
            ip = self._client_ip()
            wait = SESS.note_fail(ip)
            if wait:
                return self._send(429, {"error": "too_many", "message": "尝试次数过多，请 %d 秒后再试" % wait, "retry_after": wait})
            pwd = str(body.get("password") or "")
            if not verify_password(pwd, unlock):
                return self._send(401, {"error": "bad_password", "message": "密码错误"})
            SESS.clear_fail(ip)
            token = SESS.create()
            return self._send(200, {"ok": True, "token": token, "has_password": True})

        if path == "/api/password/clear":
            if not self._need_auth():
                return
            STORE.data["unlock"] = ""
            STORE.save()
            log("已关闭访问密码（免密码模式）")
            return self._send(200, {"ok": True, "token": SESS.create(), "has_password": False})

        if path == "/api/lock":
            SESS.drop(self._token())
            return self._send(200, {"ok": True})

        if path == "/api/unlock-password":
            if not self._need_auth():
                return
            old = str(body.get("old") or "")
            new = str(body.get("new") or "")
            current = STORE.data.get("unlock") or ""
            # 免密码模式（current 为空）下允许直接设置新密码，无需校验旧密码。
            if current and not verify_password(old, current):
                return self._send(401, {"error": "bad_password", "message": "当前密码错误"})
            err = check_password_strength(new)
            if err:
                return self._send(400, {"error": "weak_password", "message": err})
            STORE.data["unlock"] = hash_password(new)
            STORE.save()
            SESS.drop(self._token())
            token = SESS.create()
            return self._send(200, {"ok": True, "token": token, "has_password": True})

        if path == "/api/config":
            if not self._need_auth():
                return
            return self.api_save_config(body)

        if path == "/api/config/test":
            if not self._need_auth():
                return
            return self.api_test(body)

        if path == "/api/site-order":
            if not self._need_auth():
                return
            return self.api_save_site_order(body)

        if path == "/api/oneclick":
            if not self._need_auth():
                return
            return self.api_oneclick()

        if path == "/api/oneclick-whitelist":
            if not self._need_auth():
                return
            return self.api_oneclick_whitelist(body)

        if path == "/api/oneclick-whitelist-apply":
            if not self._need_auth():
                return
            return self.api_oneclick_whitelist_apply()

        if path == "/api/uninstall":
            if not self._need_auth():
                return
            return self.api_uninstall(body)

        if path == "/api/backup/restore":
            if not self._need_auth():
                return
            return self.api_backup_restore(body)

        if path == "/api/backup/recycle":
            if not self._need_auth():
                return
            return self.api_backup_recycle(body)

        return self._send(404, {"error": "not_found"})

    # ---------- 业务实现 ----------
    def api_save_site_order(self, body):
        order = body.get("order") or {}
        groups = order.get("groups") if isinstance(order, dict) else None
        items = order.get("items") if isinstance(order, dict) else None
        clean_groups = [str(k)[:120] for k in (groups or []) if isinstance(k, str) and k][:500]
        clean_items = {}
        if isinstance(items, dict):
            for gk, keys in list(items.items())[:500]:
                if not isinstance(gk, str) or not isinstance(keys, list):
                    continue
                clean_items[gk[:120]] = [str(k)[:120] for k in keys if isinstance(k, str) and k][:500]
        STORE.data["settings"]["site_order"] = {"groups": clean_groups, "items": clean_items}
        STORE.save()
        return self._send(200, {"ok": True})

    def api_save_config(self, body):
        s = STORE.data["settings"]
        if "lucky_url" in body:
            url = str(body.get("lucky_url") or "").strip()
            s["lucky_url"] = url
        if "lucky_user" in body:
            s["lucky_user"] = str(body.get("lucky_user") or "").strip()
        if "lucky_password" in body:
            pwd = body.get("lucky_password")
            if isinstance(pwd, str) and pwd != "":
                STORE.set_lucky_password(pwd)
        if "clear_lucky_password" in body and body.get("clear_lucky_password"):
            STORE.set_lucky_password("")
        if "skip_tls_verify" in body:
            s["skip_tls_verify"] = bool(body.get("skip_tls_verify"))
        if "refresh_interval" in body:
            try:
                val = int(body.get("refresh_interval"))
            except Exception:
                val = 15
            s["refresh_interval"] = max(5, min(600, val))
        # 固定关闭定时刷新：只在解锁/打开应用时读取一次。
        s["auto_refresh"] = False
        if "site_scheme" in body:
            scheme = str(body.get("site_scheme") or "https").strip().lower()
            s["site_scheme"] = scheme if scheme in ("https", "http") else "https"
        if "glass_alpha" in body:
            try:
                alpha = float(body.get("glass_alpha"))
            except Exception:
                alpha = 0.5
            s["glass_alpha"] = max(0.0, min(1.0, alpha))
        if "glass_blur" in body:
            try:
                blur = int(body.get("glass_blur"))
            except Exception:
                blur = 10
            s["glass_blur"] = max(0, min(30, blur))
        if "bg_blur" in body:
            try:
                bg_blur = int(body.get("bg_blur"))
            except Exception:
                bg_blur = 0
            s["bg_blur"] = max(0, min(100, bg_blur))
        if "wallpaper_enabled" in body:
            s["wallpaper_enabled"] = bool(body.get("wallpaper_enabled"))
        s["settings_v"] = 9
        STORE.save()
        return self._send(200, {"ok": True})

    def _client_from_settings(self, override=None):
        s = STORE.data["settings"]
        url = (override or {}).get("lucky_url") or s.get("lucky_url")
        user = (override or {}).get("lucky_user") or s.get("lucky_user")
        if override and override.get("lucky_password"):
            pwd = override.get("lucky_password")
        else:
            pwd = STORE.get_lucky_password()
        return LuckyClient(
            url,
            user,
            pwd,
            skip_tls_verify=s.get("skip_tls_verify", True),
        )

    def api_test(self, body):
        try:
            client = self._client_from_settings(body)
            info = client.test()
            version = ""
            try:
                version = client.version()
            except Exception:
                version = ""
            return self._send(
                200,
                {
                    "ok": True,
                    "version": version,
                    "legacy": info.get("legacy"),
                    "module_enabled": info.get("module_enabled"),
                    "rule_count": info.get("rule_count"),
                },
            )
        except LuckyError as exc:
            return self._send(200, {"ok": False, "message": str(exc), "kind": exc.kind})
        except Exception as exc:
            log("测试连接异常：%s" % exc)
            return self._send(200, {"ok": False, "message": "测试连接失败：%s" % exc})

    def _backup_files(self):
        folder = os.path.join(DATA_DIR, "backups")
        try:
            names = [n for n in os.listdir(folder)
                     if n.lower().endswith(".zip") and os.path.isfile(os.path.join(folder, n))]
        except Exception:
            return []
        out = []
        for n in names:
            p = os.path.join(folder, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            out.append({"name": n, "size": st.st_size, "mtime": int(st.st_mtime)})
        out.sort(key=lambda x: x["mtime"], reverse=True)
        return out

    def api_uninstall(self, body):
        if not uninstall_supported():
            return self._send(400, {"error": "unsupported", "message": "当前环境不支持应用内卸载，请在应用中心卸载"})
        if str(body.get("confirm") or "") != "UNINSTALL":
            return self._send(400, {"error": "bad_confirm", "message": "缺少卸载确认参数"})
        purge = body.get("purge") is True
        try:
            start_uninstall(purge)
        except Exception as exc:
            log("启动卸载失败：%s" % exc)
            return self._send(500, {"error": "uninstall_failed", "message": "启动卸载失败：%s" % exc})
        log("已启动卸载：%s" % ("清除数据" if purge else "保留数据"))
        return self._send(200, {
            "ok": True,
            "purge": purge,
            "message": "已开始卸载，约 10 秒后完成",
        })

    def api_backup_info(self):
        purge_expired_recycle()
        files = self._backup_files()
        wl = whitelist_backup_files(os.path.join(DATA_DIR, "backups"))
        return self._send(200, {
            "ok": True,
            "latest": files[0] if files else None,
            "count": len(files),
            "whitelist": wl,
            "whitelist_count": len(wl),
            "recycle_retention_days": RECYCLE_RETENTION_DAYS,
        })

    def api_backup_restore(self, body):
        name = os.path.basename(str((body or {}).get("name") or "").strip())
        if not WL_BACKUP_RE.match(name):
            return self._send(400, {"error": "bad_name", "message": "备份文件名不合法"})
        folder = os.path.join(DATA_DIR, "backups")
        target = os.path.realpath(os.path.join(folder, name))
        root = os.path.realpath(folder)
        if not target.startswith(root + os.sep) or not os.path.isfile(target):
            return self._send(404, {"error": "not_found", "message": "备份文件不存在"})
        s = STORE.data["settings"]
        if not (s.get("lucky_url") or "").strip():
            return self._send(200, {
                "ok": False, "error": "unconfigured",
                "message": "尚未填写 Lucky 后台地址，请先在设置里填写 Lucky 的连接信息。",
            })
        try:
            with open(target, "rb") as fp:
                blob = fp.read()
            client = self._client_from_settings()
            info = client.restore_config(name, blob)
        except LuckyError as exc:
            return self._send(200, {"ok": False, "error": exc.kind, "message": str(exc)})
        except Exception as exc:
            log("恢复白名单备份异常：%s\n%s" % (exc, traceback.format_exc()))
            return self._send(200, {"ok": False, "error": "internal",
                                    "message": "恢复备份失败：%s" % exc})
        date = (WL_BACKUP_RE.match(name).group(1) if WL_BACKUP_RE.match(name) else "")
        log("已恢复白名单备份：%s" % name)
        return self._send(200, {
            "ok": True,
            "name": name,
            "date": date,
            "port": info.get("port"),
            "confirmed": bool(info.get("confirmed")),
            "restarted": bool(info.get("restarted")),
            "message": "备份已恢复，Lucky 正在重启。",
        })

    def api_backup_recycle(self, body):
        name = str((body or {}).get("name") or "").strip()
        try:
            info = move_backup_to_recycle(name, os.path.join(DATA_DIR, "backups"))
        except LuckyError as exc:
            return self._send(200, {"ok": False, "error": exc.kind, "message": str(exc)})
        except Exception as exc:
            log("移动到回收站失败：%s\n%s" % (exc, traceback.format_exc()))
            return self._send(200, {"ok": False, "error": "internal",
                                    "message": "移动到回收站失败：%s" % exc})
        log("白名单备份已移入回收站：%s" % info.get("recycle_name"))
        return self._send(200, {"ok": True, **info})

    def api_backup_download(self, query):
        requested = ""
        if query.get("name"):
            requested = str(query.get("name")[0] or "").strip()
        files = self._backup_files()
        if requested:
            if requested != os.path.basename(requested) or not requested.lower().endswith(".zip"):
                return self._send(400, {"error": "bad_name", "message": "备份文件名不合法"})
            name = requested
        elif files:
            name = files[0]["name"]
        else:
            return self._send(404, {"error": "not_found", "message": "还没有可下载的备份"})
        folder = os.path.realpath(os.path.join(DATA_DIR, "backups"))
        target = os.path.realpath(os.path.join(folder, name))
        if os.path.dirname(target) != folder or not os.path.isfile(target):
            return self._send(404, {"error": "not_found", "message": "备份文件不存在"})
        with open(target, "rb") as fp:
            blob = fp.read()
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
        quoted = urllib.parse.quote(name, safe="")
        return self._send(200, blob, "application/zip", {
            "Content-Disposition": "attachment; filename=\"%s\"; filename*=UTF-8''%s"
                                   % (safe, quoted),
        })

    def api_oneclick(self):
        s = STORE.data["settings"]
        if not (s.get("lucky_url") or "").strip():
            return self._send(200, {
                "ok": False, "error": "unconfigured",
                "message": "尚未填写 Lucky 后台地址，请先在设置里填写 Lucky 的连接信息。",
            })
        try:
            client = self._client_from_settings()
            result = oneclick_stun_config(client, os.path.join(DATA_DIR, "backups"))
        except LuckyError as exc:
            return self._send(200, {"ok": False, "error": exc.kind, "message": str(exc)})
        except Exception as exc:
            log("一键 STUN 配置异常：%s" % exc)
            return self._send(200, {"ok": False, "error": "internal",
                                    "message": "一键 STUN 配置失败：%s" % exc})
        log("一键 STUN 配置完成：%s" % ("成功" if result.get("ok") else "部分失败"))
        return self._send(200, result)

    def api_oneclick_whitelist(self, body=None):
        s = STORE.data["settings"]
        if not (s.get("lucky_url") or "").strip():
            return self._send(200, {
                "ok": False, "error": "unconfigured",
                "message": "尚未填写 Lucky 后台地址，请先在设置里填写 Lucky 的连接信息。",
            })
        lan_nets = None
        if isinstance(body, dict) and "lan_networks" in body:
            raw = body.get("lan_networks")
            if isinstance(raw, list):
                lan_nets = [str(item) for item in raw]
            elif raw is None:
                lan_nets = None
            else:
                return self._send(200, {"ok": False, "error": "param",
                                        "message": "局域网网段参数格式不正确"})
        try:
            client = self._client_from_settings()
            result = oneclick_geocn_whitelist(client, lan_nets)
        except LuckyError as exc:
            return self._send(200, {"ok": False, "error": exc.kind, "message": str(exc)})
        except Exception as exc:
            log("一键配置白名单异常：%s\n%s" % (exc, traceback.format_exc()))
            return self._send(200, {"ok": False, "error": "internal",
                                    "message": "一键配置白名单失败：%s" % exc})
        log("一键配置白名单完成：%s" % ("成功" if result.get("ok") else "部分失败"))
        return self._send(200, result)

    def api_lan_networks(self):
        s = STORE.data["settings"]
        if not (s.get("lucky_url") or "").strip():
            return self._send(200, {
                "ok": False, "error": "unconfigured", "networks": [],
                "message": "尚未填写 Lucky 后台地址，请先在设置里填写 Lucky 的连接信息。",
            })
        try:
            client = self._client_from_settings()
            diag = {}
            items = lan_network_details(client, diag)
        except LuckyError as exc:
            return self._send(200, {"ok": False, "error": exc.kind,
                                    "networks": [], "message": str(exc)})
        except Exception as exc:
            log("读取局域网网段异常：%s\n%s" % (exc, traceback.format_exc()))
            return self._send(200, {"ok": False, "error": "internal", "networks": [],
                                    "message": "读取局域网网段失败：%s" % exc})
        return self._send(200, {
            "ok": True,
            "networks": items,
            "interfaces": (diag.get("interfaces") or [])[:12],
            "message": "" if items else "未读取到局域网 IPv4 网段",
        })

    def api_oneclick_whitelist_apply(self):
        s = STORE.data["settings"]
        if not (s.get("lucky_url") or "").strip():
            return self._send(200, {
                "ok": False, "error": "unconfigured",
                "message": "尚未填写 Lucky 后台地址，请先在设置里填写 Lucky 的连接信息。",
            })
        try:
            client = self._client_from_settings()
            result = oneclick_apply_whitelist_global(client, os.path.join(DATA_DIR, "backups"))
        except LuckyError as exc:
            return self._send(200, {"ok": False, "error": exc.kind, "message": str(exc)})
        except Exception as exc:
            log("全局应用白名单安全方案异常：%s\n%s" % (exc, traceback.format_exc()))
            return self._send(200, {"ok": False, "error": "internal",
                                    "message": "全局应用白名单安全方案失败：%s" % exc})
        log("全局应用白名单安全方案完成：%s" % ("成功" if result.get("ok") else "部分失败"))
        return self._send(200, result)

    def api_stun(self):
        s = STORE.data["settings"]
        if not (s.get("lucky_url") or "").strip():
            return self._send(
                200,
                {
                    "ok": False,
                    "kind": "unconfigured",
                    "message": "尚未填写 Lucky 后台地址，请点击右上角「设置」填写 Lucky 的访问地址、账号与密码。",
                    "rules": [],
                    "updated_at": int(time.time()),
                },
            )
        try:
            client = self._client_from_settings()
            enabled, rules, stats = client.stun_rules()
        except LuckyError as exc:
            return self._send(
                200,
                {
                    "ok": False,
                    "message": str(exc),
                    "kind": exc.kind,
                    "rules": [],
                    "updated_at": int(time.time()),
                },
            )
        except Exception as exc:
            log("读取 STUN 失败：%s\n%s" % (exc, traceback.format_exc()))
            return self._send(
                200,
                {"ok": False, "message": "读取 STUN 结果失败：%s" % exc, "rules": [], "updated_at": int(time.time())},
            )
        views = [rule_view(r, stats, s) for r in rules]
        views.sort(key=lambda x: (not x["online"], x["name"]))
        return self._send(
            200,
            {
                "ok": True,
                "module_enabled": enabled,
                "rules": views,
                "updated_at": int(time.time()),
            },
        )


    def api_sites(self):
        s = STORE.data["settings"]
        if not (s.get("lucky_url") or "").strip():
            return self._send(200, {
                "ok": False, "kind": "unconfigured",
                "message": "尚未填写 Lucky 后台地址，请点击右上角「设置」填写 Lucky 的访问地址、账号与密码。",
                "groups": [], "updated_at": int(time.time())})
        try:
            client = self._client_from_settings()
            enabled, rules, stats = client.stun_rules()
            try:
                web = client.web_rules()
                web_ok, web_msg = True, ""
            except LuckyError as exc:
                if exc.kind == "unsupported":
                    web, web_ok, web_msg = [], False, str(exc)
                else:
                    raise
            ddns_domains, ddns_ok, ddns_msg = [], True, ""
            try:
                ddns_domains = ddns_ipv4_domains(client.ddns_tasklist())
                if not ddns_domains:
                    ddns_msg = ("未在「动态域名 - 任务记录」读到 IPv4 · 默认线路的泛域名，"
                                "已按 Web 服务域名中的 v4 后缀匹配。")
            except LuckyError as exc:
                ddns_ok = False
                ddns_msg = str(exc) if exc.kind != "unsupported" else (
                    "当前 Lucky 不支持动态域名任务接口，已按 Web 服务域名中的 v4 后缀匹配。")
        except LuckyError as exc:
            return self._send(200, {"ok": False, "message": str(exc), "kind": exc.kind,
                                    "groups": [], "updated_at": int(time.time())})
        except Exception as exc:
            log("读取 Web 服务失败：%s\n%s" % (exc, traceback.format_exc()))
            return self._send(200, {"ok": False, "message": "读取 Web 服务规则失败：%s" % exc,
                                    "groups": [], "updated_at": int(time.time())})
        groups = sites_view(web, rules, s, ddns_domains)
        return self._send(200, {
            "ok": True,
            "web_ok": web_ok,
            "message": web_msg,
            "module_enabled": enabled,
            "groups": groups,
            "ddns": {"ok": ddns_ok, "domains": ddns_domains, "message": ddns_msg},
            "stun_count": len(rules),
            "web_count": len(web),
            "updated_at": int(time.time()),
        })


def check_password_strength(pwd):
    if not pwd or len(pwd) < 4:
        return "访问密码至少 4 位"
    if len(pwd) > 128:
        return "访问密码过长"
    return None


class ThreadedHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        # 避免 HTTPServer.server_bind 内的 socket.getfqdn 触发 idna 编码
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host if isinstance(host, str) else "0.0.0.0"
        self.server_port = port


class ThreadedUnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = "stunlink"
        self.server_port = 0


def _start_unix(sock_path):
    """监听飞牛统一网关的 Unix Socket，失败返回 None。"""
    if not sock_path:
        return None
    try:
        os.makedirs(os.path.dirname(sock_path), exist_ok=True)
    except Exception:
        pass
    if os.path.exists(sock_path):
        try:
            os.unlink(sock_path)
        except Exception as exc:
            log("清理旧 Socket 失败：%s" % exc)
    try:
        srv = ThreadedUnixHTTPServer(sock_path, Handler)
        try:
            os.chmod(sock_path, 0o666)
        except Exception:
            pass
        threading.Thread(target=srv.serve_forever, name="unix-http", daemon=True).start()
        log("统一网关 Socket 已监听：%s" % sock_path)
        return srv
    except Exception as exc:
        log("统一网关 Socket 监听失败：%s" % exc)
        return None


def main():
    global DATA_DIR, STORE
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.environ.get("TRIM_SERVICE_PORT") or DEFAULT_PORT))
    parser.add_argument("--data", default=os.environ.get("DATA_DIR") or DATA_DIR)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--sock", default=os.environ.get("GATEWAY_SOCK") or "")
    parser.add_argument("--reset-password", action="store_true",
                        help="清除访问密码（忘记密码时使用，随后免密码进入）")
    parser.add_argument("--set-password", default="",
                        help="直接设置访问密码，留空表示不修改")
    args = parser.parse_args()

    DATA_DIR = args.data
    os.makedirs(DATA_DIR, exist_ok=True)
    STORE = Store(DATA_DIR)

    if args.reset_password or args.set_password:
        # 维护命令：不启动服务，只改配置；运行中的进程需重启才能读到新配置。
        if args.set_password:
            err = check_password_strength(args.set_password)
            if err:
                print("设置失败：%s" % err)
                raise SystemExit(2)
            STORE.data["unlock"] = hash_password(args.set_password)
            STORE.save()
            print("已设置新的访问密码。请执行 /etc/init.d/stunlink restart 使其生效。")
        else:
            STORE.data["unlock"] = ""
            STORE.save()
            print("已清除访问密码（免密码模式）。请执行 /etc/init.d/stunlink restart 使其生效。")
        return

    removed = purge_expired_recycle()
    if removed:
        log("回收站已清理过期备份 %d 个" % removed)
    start_recycle_cleaner()

    unix_srv = _start_unix(args.sock)

    tcp_srv = None
    try:
        tcp_srv = ThreadedHTTPServer((args.host, args.port), Handler)
        log("端口服务已监听：%s:%s" % (args.host, args.port))
    except Exception as exc:
        log("端口 %s 监听失败（不影响网关访问）：%s" % (args.port, exc))

    if tcp_srv is None and unix_srv is None:
        log("没有可用的监听方式，退出")
        raise SystemExit(1)

    log("服务启动完成（数据目录 %s）" % DATA_DIR)
    print("StunLink ready: tcp=%s unix=%s" % (bool(tcp_srv), bool(unix_srv)), flush=True)

    try:
        if tcp_srv is not None:
            tcp_srv.serve_forever()
        else:
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        for srv in (tcp_srv, unix_srv):
            if srv is not None:
                try:
                    srv.server_close()
                except Exception:
                    pass


if __name__ == "__main__":
    main()
