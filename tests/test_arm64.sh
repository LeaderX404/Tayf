#!/bin/sh
set -eu
probe=$(./build/tayf probe) || exit $?
test "$probe" = TAYF_KVM_READY
smoke=$(./build/tayf smoke) || exit $?
test "$smoke" = TAYF_GUEST_OK
printf '%s\n' "$probe" "$smoke"
