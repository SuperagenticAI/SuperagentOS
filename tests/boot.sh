#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# This script never passes a host block device to QEMU.
set -euo pipefail
umask 022
cd "$(dirname "$0")/.."
arch=${ARCH:-$(dpkg --print-architecture)}
case "$arch" in
    amd64)
        machine=q35
        emulator=qemu-system-x86_64
        fw=${OVMF_DIR:-/usr/share/OVMF}/OVMF
        suffix=_4M
        ;;
    arm64)
        machine=virt
        emulator=qemu-system-aarch64
        fw=${AAVMF_DIR:-/usr/share/AAVMF}/AAVMF
        suffix=
        ;;
    *) exit 2 ;;
esac
name=superagentos-$(<VERSION)-$arch
iso="$PWD/out/$name.iso"
[[ -f $iso ]]
(cd out && sha256sum -c "$name.sha256")
state=$(mktemp -d)
logs="$PWD/out/test-$arch"
mkdir -p "$logs" "$state/www"
pid="" server=""
cleanup() {
    local rc=$?
    if ((rc)); then
        tail -n 70 "$logs/"*.log >&2 || true
    fi
    for job in "$pid" "$server"; do
        if [[ -n $job ]]; then kill "$job" 2>/dev/null || true; wait "$job" || true; fi
    done
    rm -rf -- "$state"
}
trap cleanup EXIT
trap 'exit 1' INT TERM
ssh-keygen -q -t ed25519 -N '' -f "$state/id"
python3 tools/seed.py "$state/id.pub" --output "$state/seed.iso"
qemu-img create -q -f qcow2 "$state/blank.qcow2" 12G
cp "${fw}_VARS${suffix}.fd" "$state/vars.fd"
port=$((20000 + RANDOM % 10000))
phase=
start() {
    # Access can change between QEMU launches on ephemeral runners.
    local accel=(-accel tcg -cpu max)
    if [[ -w /dev/kvm && $(dpkg --print-architecture) == "$arch" ]]; then
        # KVM permissions may disappear even after a successful probe.
        accel=(-accel kvm -accel tcg -cpu max)
    fi
    # Keep two guest CPUs but serialize software translation of the ARM
    # live kernel. Exercise the same setting as the live QA guests.
    if [[ $arch == arm64 && $1 == live* ]]; then
        accel=("${accel[@]/%tcg/tcg,thread=single}")
    fi
    if [[ -n ${QEMU_DATA:-} ]]; then accel+=(-L "$QEMU_DATA"); fi
    phase=$1
    shift
    : > "$logs/$phase.log"
    echo "Booting $arch $phase with ${accel[*]}"
    "$emulator" -machine "$machine" "${accel[@]}" -m 3072 -smp 2 -device virtio-rng-pci \
        -display none -vga none -monitor none -serial "file:$logs/$phase.log" \
        -drive if=pflash,format=raw,readonly=on,file="${fw}_CODE${suffix}.fd" \
        -drive if=pflash,format=raw,file="$state/vars.fd" \
        -drive if=none,id=target,format=qcow2,file="$state/blank.qcow2" \
        -device virtio-blk-pci,drive=target,serial=SAOS-TEST,bootindex=2 \
        -nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:$port-:22 "$@" &
    pid=$!
}
guest() {
    ssh -F /dev/null -i "$state/id" -p "$port" -o BatchMode=yes -o IdentitiesOnly=yes \
        -o ConnectTimeout=12 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 \
        -o UserKnownHostsFile="$state/$phase.known" -o StrictHostKeyChecking=yes \
        -o GlobalKnownHostsFile=/dev/null -o HostKeyAlias=saos-instance -o IdentityAgent=none \
        agent@127.0.0.1 "$@"
}
ready() {
    local until_time=$((SECONDS + ${BOOT_TIMEOUT:-600})) id key
    while ((SECONDS < until_time)); do
        kill -0 "$pid" || return 1
        if [[ ! -s $state/$phase.known ]]; then
            # Pin the key from this QEMU process before the first SSH request.
            # Reboot reuses the installed identity and cannot change this pin.
            key=$(tr -d '\r' < "$logs/$phase.log" | sed -nE 's/^SAOS_HOST_KEY (ssh-ed25519 [A-Za-z0-9+/]{68})$/\1/p')
            if [[ -z $key ]]; then sleep 2; continue; fi
            [[ $key != *$'\n'* ]]
            echo "saos-instance $key" > "$state/$phase.known"
        fi
        if id=$(guest 'cat /proc/sys/kernel/random/boot_id' </dev/null 2>"$logs/ssh.log") &&
            [[ $id =~ ^[0-9a-f-]{36}$ && $id != "${1:-}" ]]; then
            boot_id=$id
            echo "SSH ready: $boot_id"
            return
        fi
        sleep 4
    done
    echo "Timed out waiting for a new boot" >&2
    return 1
}
poweroff() {
    guest 'sudo -n systemctl poweroff' || [[ $? == 255 ]]
    for _ in {1..90}; do
        if ! kill -0 "$pid" 2>/dev/null; then wait "$pid"; pid=; return; fi
        sleep 2
    done
    return 1
}
live_boot() {
    start "$1" -no-reboot -device virtio-scsi-pci,id=scsi \
        -drive if=none,id=live,format=raw,media=cdrom,readonly=on,file="$iso" \
        -device scsi-cd,drive=live,bus=scsi.0,bootindex=1 \
        -drive if=none,id=seed,format=raw,media=cdrom,readonly=on,file="$state/seed.iso" \
        -device scsi-cd,drive=seed,bus=scsi.0
    ready
    live_id=$boot_id
}
if [[ ${REPEAT_LIVE:-0} == 1 ]]; then
    live_boot live-first
    guest "grep -qw boot=live /proc/cmdline && sudo -n true"
    first_live_id=$live_id
    poweroff
fi
live_boot live
if [[ ${REPEAT_LIVE:-0} == 1 ]]; then
    [[ $first_live_id != "$live_id" ]]
    [[ $(<"$state/live-first.known") != "$(<"$state/live.known")" ]]
    echo 'PASS two consecutive installer boots with independent SSH identities'
fi
guest 'bash -seuo pipefail' <<'LIVE'
saos info | jq -e '.live and .passwordless_root'
saos disks | jq -e 'any(.blockdevices[]; .path == "/dev/vda" and .serial == "SAOS-TEST")'
sudo -n sa-install /dev/vda
if sudo -n sa-install /dev/vda --confirm-blank /dev/vdb; then exit 1; fi
sudo -n sa-install /dev/vda --confirm-blank /dev/vda
if sudo -n sa-install /dev/vda; then exit 1; fi
LIVE
poweroff
start installed
ready "$live_id"
first_id=$boot_id
# Serve only a tiny package and optional test fixture on the QEMU host gateway.
mkdir -p "$state/pkg/DEBIAN" "$state/pkg/usr/share/saos-test"
chmod 755 "$state/pkg/DEBIAN"
cat > "$state/pkg/DEBIAN/control" <<'PKG'
Package: saos-test
Version: 1
Architecture: all
Maintainer: SuperagentOS CI <ci@example.invalid>
Description: Offline persistence probe
PKG
echo installed > "$state/pkg/usr/share/saos-test/result"
dpkg-deb --root-owner-group --build "$state/pkg" "$state/www/test.deb"
# Both GitHub architecture jobs test the pinned Monty runtime after installation.
monty_smoke=${MONTY_SMOKE:-${GITHUB_ACTIONS:-false}}
if [[ $monty_smoke == true ]]; then
    PYTHONPATH=rootfs/usr/local/lib/superagentos python3 - "$arch" "$state/www" <<'WHEELS'
import sys
from pathlib import Path
import installers
for wheel in installers.catalog()["monty"][sys.argv[1]]:
    installers.fetch(wheel, Path(sys.argv[2]), None)
WHEELS
fi
if [[ -n ${CODEX_ARCHIVE:-} ]]; then cp "$CODEX_ARCHIVE" "$state/www/codex.tgz"; fi
if [[ -n ${CLIENTS_ARCHIVE:-} ]]; then cp "$CLIENTS_ARCHIVE" "$state/www/clients.tar.zst"; fi
python3 -u -m http.server 0 --bind 127.0.0.1 --directory "$state/www" > "$logs/http.log" 2>&1 &
server=$!
for _ in {1..40}; do
    http_port=$(sed -n 's/.* port \([0-9]*\) .*/\1/p' "$logs/http.log")
    if [[ -n $http_port ]]; then break; fi
    sleep .25
done
[[ $http_port =~ ^[0-9]+$ ]]
url=http://10.0.2.2:$http_port
digest=$(sha256sum "$state/www/test.deb" | cut -d' ' -f1)
guest "bash -seuo pipefail -- $url $digest $arch" <<'INSTALLED'
saos info | jq -e '.live == false and .passwordless_root and (.tools | all(. != null))'
test "$(dpkg --print-architecture)" = "$3"
test "$(findmnt -no FSTYPE /)" = ext4
test "$(findmnt -no FSTYPE /boot/efi)" = vfat
test "$(stat -c %a /etc/fstab)" = 644
grep -w /dev/zram0 /proc/swaps
test "$(id -un)" = agent
saos ready --json | jq -e '.ready'
saos agent list | jq -e 'length == 5 and all(.action == "install")'
saos provision --space onboard | jq -e '.applied == false'
test ! -e /work/onboard
saos provision --space onboard --apply | jq -e '.applied'
saos provision --space onboard --apply | jq -e '.space.action == "use"'
saos space status onboard | jq -r .id > /work/space-id
saos ready --space onboard --json | jq -e '.ready'
python3 -c 'import brotli'
test -x /usr/bin/prlimit && test -x /usr/bin/setpriv
test -f /usr/share/python-wheels/pip-*.whl
for service in nftables systemd-networkd systemd-resolved ssh; do systemctl is-active "$service"; done
ip -4 route show default | grep -w default
curl -fsS --max-time 45 "$1/test.deb" -o /tmp/test.deb
echo "$2  /tmp/test.deb" | sha256sum -c -
sudo -n apt-get install -y /tmp/test.deb
cd /work
systemd-run --user --wait --pipe --working-directory=/work python3 -c 'from pathlib import Path; Path("result").write_text(str(sum(range(101))))'
test "$(cat result)" = 5050
cat /etc/machine-id > machine
if sudo -n sa-install /dev/vda; then exit 1; fi
INSTALLED
guest 'cat > /work/worker && chmod 700 /work/worker' < examples/sum-worker.py
guest 'cat > /work/resume.py && chmod 700 /work/resume.py' < tests/resume-worker.py
guest 'bash -seuo pipefail' <<'TASK'
cd /work
saos exec --inline 2 -- bash -c 'echo execution-test' > execution.json
jq -e '.exit_code == 0 and .inline_truncated' execution.json
saos task run '1 100' --worker ./worker --max-depth 2 > run.json
jq -e '.result == "5050" and .status == "completed"' run.json
saos memory put sum --tag invoice --source result < run.json
cat /proc/sys/kernel/random/boot_id > resume.boot
rc=0
saos workspace create resumable
cp resume.boot resumable/
saos task run test --workspace resumable --overlay --jobs 1 --worker ./resume.py > resume.json || rc=$?
test "$rc" = 1
jq -e '.status == "failed"' resume.json
saos-probe mcp -- saos mcp serve | jq -e '.tools | length == 4'
TASK
guest "cat > /work/protocols.py && python3 /work/protocols.py -v" < tests/protocols.py
tar -C tests -cf - primitives.py interfaces.py |
    guest 'mkdir -p /work/installed-checks && cd /work/installed-checks && tar xf - && SAOS_CLI=/usr/local/bin/saos python3 interfaces.py -v'
echo 'PASS installed MCP, HTTP, local A2A and large-file context'
if [[ -n ${CODEX_ARCHIVE:-} ]]; then
    guest "cat > /work/agent.py" < tests/agent.py
    guest "bash -seuo pipefail -- $url $arch" < tests/codex.sh
fi
if [[ $monty_smoke == true ]]; then
    guest "bash -seuo pipefail -- $url $arch" < tests/monty.sh
fi
echo 'Rebooting installed system'
guest 'sudo -n systemctl reboot' || [[ $? == 255 ]]
ready "$first_id"
guest 'bash -seuo pipefail' <<'REBOOT'
saos info | jq -e '.live == false and .passwordless_root'
cmp /work/machine /etc/machine-id
test "$(saos workspace status onboard | jq -r .id)" = "$(cat /work/space-id)"
cd /work
saos task resume "$(jq -r .run resume.json)" | jq -e '.result == "saved resumed"'
echo "PASS resumable task crossed a real VM reboot with OverlayFS branches"
action=$(jq -r .run execution.json)
saos output "$action" | jq -e '.data == "execution-test\n"'
saos trace export "$action" | jq -se '.[-1].event == "exec.end"'
saos memory search completed --tag invoice | jq -e '.[0].key == "sum"'
test "$(cat result)" = 5050
saos memory get sum | jq -e '(.stale == false) and (.value | fromjson | .result == "5050")'
saos task show "$(jq -r .run run.json)" | jq -e '.status == "completed" and (.tasks | length == 7)'
echo changed > result
rc=0
saos memory get sum > stale.json || rc=$?
test "$rc" = 3
jq -e '.stale and (has("value") | not)' stale.json
saos memory forget sum
printf 5050 > result
echo 'PASS recursive workers, durable trace, memory and invalidation'
test "$(cat /usr/share/saos-test/result)" = installed
dpkg-query -W saos-test
ip -4 route show default | grep -w default
REBOOT
if [[ -n ${CLIENTS_ARCHIVE:-} ]]; then
    digest=$(sha256sum "$state/www/clients.tar.zst" | cut -d' ' -f1)
    guest "bash -seuo pipefail -- $url $digest" <<'CLIENTS'
mkdir /work/clients
cd /work/clients
curl -fsS --max-time 300 "$1/clients.tar.zst" -o clients.tar.zst
echo "$2  clients.tar.zst" | sha256sum -c -
tar --zstd -xf clients.tar.zst
PYTHONPATH="$PWD/python" python3 python/bin/superqode --version
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
./claude --version
saos-probe mcp ./claude mcp serve | jq -e '.tools | length > 0'
CLIENTS
fi
poweroff
echo "PASS $name: UEFI install, disk-only boot, network, apt, user job, reboot and persistence"
