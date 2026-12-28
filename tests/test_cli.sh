#!/bin/sh
set -eu
test "$(./build/tayf --help)" = 'usage: tayf {probe|smoke} or tayf {plan|stage|boot} Image board.dtb [initrd]'
d=$(mktemp -d)
trap 'rm -f "$d/out" "$d/err"; rmdir "$d"' EXIT
rc=0
./build/tayf nope >"$d/out" 2>"$d/err" || rc=$?
test "$rc" = 2
test ! -s "$d/out"
grep -Fxq 'usage: tayf {probe|smoke} or tayf {plan|stage|boot} Image board.dtb [initrd]' "$d/err"
if [ "$(uname -sm)" != 'Linux aarch64' ]; then
    for cmd in probe smoke; do
        rc=0
        ./build/tayf "$cmd" >"$d/out" 2>"$d/err" || rc=$?
        test "$rc" = 77
        test ! -s "$d/out"
        grep -Fxq 'Tayf requires Linux ARM64 with /dev/kvm' "$d/err"
    done
    rc=0
    ./build/tayf boot absent absent >"$d/out" 2>"$d/err" || rc=$?
    test "$rc" = 77
    test ! -s "$d/out"
fi
printf '%s\n' 'CLI contract passed'
