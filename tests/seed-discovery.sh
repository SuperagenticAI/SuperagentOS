#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Fake device inventory only. Never query the machine running the test.
set -euo pipefail
source rootfs/usr/local/lib/superagentos/seed.sh
mode=delayed
round=0
udevadm() {
    round=$((round+1))
    [[ $mode != delayed || $round -gt 1 ]]
}
sleep() {
    # Bound the mock even if a regression loops indefinitely.
    if ((round > 6)); then SECONDS=$((SECONDS+90)); fi
}
timeout() {
    [[ $* == '-k 1 5 lsblk -nrpo PATH,LABEL' ]] || return 1
    case $mode:$round in
        delayed:2) echo '/dev/partial SAOS_SEED'; return 1 ;;
        delayed:3|absent:*) echo '/dev/sr0 SUPERAGENTOS' ;;
        delayed:*) printf '/dev/sr0 SUPERAGENTOS\n/dev/sr1 SAOS_SEED\n' ;;
        duplicate:*) printf '/dev/sr0 SAOS_SEED\n/dev/sr1 SAOS_SEED\n' ;;
        broken:*) echo '/dev/partial SAOS_SEED'; return 1 ;;
    esac
}
[[ $(find_seed) == /dev/sr1 ]]
for mode in absent duplicate broken; do
    if result=$(find_seed) || [[ -n $result ]]; then exit 1; fi
done
echo "PASS delayed seed, busy queue, partial inventory, missing and duplicate labels"

# Exercise the same policy as enroll without touching block devices.
lsblk() {
    case "$*" in
        '-bdnro RM,RO,TRAN,SIZE /dev/sda') echo "$properties" ;;
        '-dnro RM '*) echo "${properties%% *}" ;;
        *) return 1 ;;
    esac
    [[ $mode != failed ]]
}
reject() {
    if valid_seed_media "$@"; then echo "Unexpected seed acceptance: $*" >&2; exit 1; fi
}
mode=ok
properties='0 1 usb 8388608'
valid_seed_media 1 apple /dev/sda
reject 0 apple /dev/sda
reject 1 apple /dev/sdb
reject 1 kvm /dev/sda
reject 0 '' /dev/sda
mode=failed
reject 1 apple /dev/sda
mode=ok
for properties in '1 1 usb 8388608' '0 0 usb 8388608' '0 1 sata 8388608' '0 1 usb 8388607'; do
    reject 1 apple /dev/sda
done
properties='1 1 usb 8388608'
valid_seed_media 1 kvm /dev/sr0
valid_seed_media 0 '' /dev/sdb1
echo "PASS Apple template USB restrictions and ordinary removable media"
