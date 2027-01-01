#!/usr/bin/env python3
# ps5blu-push.py <host> <port> <elf> [attempts] — 越狱成功后把 autoloader/插件管理器 ELF 推到 PS5 elfldr
import os, socket, sys, time
host, port, path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
attempts = int(sys.argv[4]) if len(sys.argv) > 4 else 35
data = open(path, "rb").read()
# 防呆：v1.2.2 的 ipk 曾把 pldmgr 自动 strip 成 2,843,900 B，推给 elfldr 会 BrokenPipe 并把 9021 弄挂
if data[:4] != b'\x7fELF' or len(data) != 2845144:
    print(f"PUSH_BAD_ELF size={len(data)} path={path} (expect 2845144 original unstripped pldmgr)")
    sys.exit(2)
for n in range(1, attempts + 1):
    try:
        s = socket.create_connection((host, port), timeout=5)
        s.sendall(data)
        try: s.shutdown(socket.SHUT_WR)
        except OSError: pass
        s.settimeout(1.0)
        try: resp = s.recv(256)
        except Exception: resp = b""
        s.close()
        print(f"PUSH_OK attempt={n} bytes={len(data)} target={host}:{port} resp={resp[:60]!r}")
        sys.exit(0)
    except Exception as e:
        print(f"PUSH_RETRY attempt={n}/{attempts} {host}:{port} err={e!r}")
        time.sleep(min(1.0, 0.2 * n))  # zh tune: fast first retries (0.2s,0.4s,...) then 1.0s
print("PUSH_FAILED")
sys.exit(1)