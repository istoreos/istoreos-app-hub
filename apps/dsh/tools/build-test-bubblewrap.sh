#!/bin/bash
# Reproducible static qualification candidate, not an SDK/public release.
# Invoke through /var/cache/build-cache/run.sh; final SDK recipe lives in kaiplus.
set -euo pipefail
: "${BUILD_CACHE_WORK_DIR:?Load the SSD cache environment}"
target=${1:-x86_64-linux-musl}
case "$target" in x86_64-linux-musl|aarch64-linux-musl) ;; *) exit 2;; esac
compiler=/projects/workspace-linkease-ubuntu/toolchains/zig/0.15.2/x86_64-linux/zig
directory="$BUILD_CACHE_WORK_DIR/dsh-bubblewrap-$target"
mkdir -p "$directory/src"
cd "$directory/src"
curl -fsSL --retry 2 https://github.com/containers/bubblewrap/releases/download/v0.13.1/bubblewrap-0.13.1.tar.xz -o bubblewrap.tar.xz
echo '0e85c8702248b8dd64144f594147553650cdd0e4c951690345faace79c217c4d  bubblewrap.tar.xz' | sha256sum -c -
curl -fsSL --retry 2 https://www.kernel.org/pub/linux/libs/security/linux-privs/libcap2/libcap-2.69.tar.xz -o libcap.tar.xz
echo 'f311f8f3dad84699d0566d1d6f7ec943a9298b28f714cae3c931dfd57492d7eb  libcap.tar.xz' | sha256sum -c -
tar -xf bubblewrap.tar.xz
tar -xf libcap.tar.xz
make -C libcap-2.69/libcap -j4 libcap.a CC="$compiler cc -target $target" BUILD_CC=cc \
  AR="$compiler ar" RANLIB="$compiler ranlib" SHARED=no PTHREADS=no GOLANG=no USE_GPERF=no \
  CFLAGS='-O2 -Iinclude -Iinclude/uapi -D_GNU_SOURCE -D_LARGEFILE64_SOURCE -D_FILE_OFFSET_BITS=64'
cd bubblewrap-0.13.1
printf '#define PACKAGE_STRING "bubblewrap 0.13.1"\n' >config.h
"$compiler" cc -target "$target" -static -O2 -D_GNU_SOURCE -I. -I../libcap-2.69/libcap/include \
  bubblewrap.c bind-mount.c network.c utils.c chroot_realpath.c safe_openat.c \
  ../libcap-2.69/libcap/libcap.a -o "$directory/bwrap"
sha256sum "$directory/bwrap"
