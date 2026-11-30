#!/bin/sh
# Fault injection only; used through a private PATH on acceptance devices.
set -eu
root="${OCTOP_FAULT_ROOT:?}"
mode="$(cat "$root/mode")"
printf '%s\n' "${1:-}" >> "$root/commands"
if [ "${1:-}" = image ] && [ "${2:-}" = inspect ]; then
    case "$mode" in pull) exit 1 ;; digest) printf 'sha256:wrong\n'; exit 0 ;; esac
fi
if [ "${1:-}" = pull ]; then
    case "$mode" in pull) exit 42 ;; digest) exit 0 ;; esac
fi
case " $* " in
    *' --name octop-candidate '*)
        case "$mode" in
            create) exit 42 ;;
            pause)
                touch "$root/ready"
                count=0
                while [ ! -f "$root/release" ] && [ "$count" -lt 120 ]; do sleep 1; count=$((count + 1)); done
                touch "$root/released"
                exit 42 ;;
            write|corrupt)
                /usr/bin/docker "$@"
                /usr/bin/docker exec -e OCTOP_ACCEPTANCE=M6 -i octop-candidate python - mutate < "$root/fixture.py" > "$root/mutation.json"
                if [ "$mode" = corrupt ]; then
                    backup="$(cat /etc/octop/transaction/backup_data)"
                    cp "$backup/data.tar" "$backup/data.tar.m6-intact"
                    printf 'M6 controlled checksum fault\n' >> "$backup/data.tar"
                fi
                exit 42 ;;
            health)
                /usr/bin/docker "$@"
                /usr/bin/docker stop -t 1 octop-candidate >/dev/null
                exit 0 ;;
        esac ;;
esac
exec /usr/bin/docker "$@"
