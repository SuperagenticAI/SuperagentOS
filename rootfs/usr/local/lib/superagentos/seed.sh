# shellcheck shell=bash
# SPDX-License-Identifier: Apache-2.0
# Called by enroll after it irrevocably consumes the template marker.
find_seed() {
    local deadline=$((SECONDS + 75)) snapshot reason=missing previous=
    local -a seeds
    while ((SECONDS < deadline)); do
        # A busy coldplug queue is transient. Never use an incomplete inventory
        # or select the first match when two devices carry the same label.
        if ! udevadm settle --timeout=5; then
            reason='device queue still busy'
        elif ! snapshot=$(timeout -k 1 5 lsblk -nrpo PATH,LABEL); then
            reason='device inventory unavailable'
        else
            mapfile -t seeds < <(awk '$2=="SAOS_SEED" {print $1}' <<< "$snapshot")
            case ${#seeds[@]} in
                0) reason='no matching label' ;;
                1) printf '%s\n' "${seeds[0]}"; return 0 ;;
                *) echo 'Missing or ambiguous SAOS_SEED. Multiple labels.' >&2; return 1 ;;
            esac
        fi
        if [[ $reason != "$previous" ]]; then
            echo "Waiting for SAOS_SEED ($reason)." >&2
            previous=$reason
        fi
        sleep 1
    done
    echo "Missing or ambiguous SAOS_SEED. Last scan ($reason)." >&2
    return 1
}
