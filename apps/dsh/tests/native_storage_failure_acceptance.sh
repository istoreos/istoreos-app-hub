#!/bin/sh
set -eu
base="$(uci -q get 'dsh.@main[0].native_base_dir')"
case "$base" in /mnt/*/Configs/DSH-Native-Acceptance-20261201) ;; *) exit 2;; esac
helper=/usr/libexec/istorec/dsh-native.sh
runtime=/usr/share/dsh/native/runtime.lua
original="$(readlink "$base/current")"
out="$base/log/storage-acceptance.jsonl"
: >"$out"
if lua "$runtime" preflight /mnt/dsh-native-absent-disk-20261202/app >"$base/log/test-missing-disk.log" 2>&1; then exit 1; fi
printf '{"check":"missing-disk-rejected","ok":true}\n' >>"$out"
link="$base/test-storage-symlink"
[ ! -e "$link" ] && [ ! -L "$link" ]
ln -s "$base" "$link"
cleanup() {
	umount "$base/test-storage-tools/mount-target" 2>/dev/null || true
	rm -f "$link"; rm -rf "$base/test-storage-tools" "$base/test-unmanaged"
}
trap cleanup EXIT HUP INT TERM
if lua "$runtime" preflight "$link/app" >"$base/log/test-symlink.log" 2>&1; then exit 1; fi
printf '{"check":"symlink-parent-rejected","ok":true}\n' >>"$out"
root="$(uci -q get mise.main.storage_root)"
if lua "$runtime" preflight "$root/DSHNative" >"$base/log/test-overlap.log" 2>&1; then exit 1; fi
printf '{"check":"shared-runtime-overlap-rejected","ok":true}\n' >>"$out"
mkdir "$base/test-unmanaged"
printf 'foreign\n' >"$base/test-unmanaged/foreign-data"
if lua "$runtime" preflight "$base/test-unmanaged" >"$base/log/test-unmanaged.log" 2>&1; then exit 1; fi
printf '{"check":"unmanaged-nonempty-directory-rejected","ok":true}\n' >>"$out"
mkdir "$base/test-storage-tools"
cat >"$base/test-storage-tools/df" <<'SH'
#!/bin/sh
echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'
echo '/dev/acceptance 10485760 10484736 1024 99% /mnt/acceptance'
SH
chmod 755 "$base/test-storage-tools/df"
if PATH="$base/test-storage-tools:$PATH" "$helper" upgrade >"$base/log/test-no-space.log" 2>&1; then exit 1; fi
grep -q 'requires 4 GiB' "$base/log/test-no-space.log"
[ "$(readlink "$base/current")" = "$original" ]
[ ! -d "$base/transaction" ]
"$helper" health
printf '{"check":"insufficient-space-preserves-old-service","ok":true}\n' >>"$out"
# Four GiB alone is insufficient when user data must also be snapshotted.
sed -i 's/10484736 1024/6291456 4194304/' "$base/test-storage-tools/df"
if PATH="$base/test-storage-tools:$PATH" "$helper" upgrade >"$base/log/test-data-budget.log" 2>&1; then exit 1; fi
grep -q 'two copies of user data' "$base/log/test-data-budget.log"
[ "$(readlink "$base/current")" = "$original" ]
"$helper" health
printf '{"check":"backup-and-restoration-space-budgeted","ok":true}\n' >>"$out"
mkdir "$base/test-storage-tools/mount-source" "$base/test-storage-tools/mount-target"
mount --bind "$base/test-storage-tools/mount-source" "$base/test-storage-tools/mount-target"
if lua "$runtime" preflight "$base" >"$base/log/test-nested-mount.log" 2>&1; then exit 1; fi
umount "$base/test-storage-tools/mount-target"
printf '{"check":"nested-mount-rejected-before-rename-transactions","ok":true}\n' >>"$out"
cat "$out"
