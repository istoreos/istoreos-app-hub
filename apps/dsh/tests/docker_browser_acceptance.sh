#!/bin/sh
set -eu
# Feed the administrator authorization privately; never include it in evidence.
{
  { printf dsh:; cat /etc/dsh/admin.key; } | base64 | tr -d '\n'
  printf '\n'
  cat /usr/share/dsh/tests/browser_acceptance_advanced.mjs
} | docker exec -i -e "DSH_TEST_BASE=$1" dsh sh -c \
  'IFS= read -r DSH_TEST_AUTHORIZATION; export DSH_TEST_AUTHORIZATION; exec node --input-type=module'
