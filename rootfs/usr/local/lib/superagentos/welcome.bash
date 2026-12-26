# shellcheck shell=bash
# SPDX-License-Identifier: Apache-2.0
# Sourced at the end of the agent's .bashrc. Keep command channels silent.
[[ $- == *i* && -t 0 && -t 1 && -n ${SSH_TTY:-} && ! -e ~/.hushlogin ]] || return 0
shopt -q login_shell || return 0

_saos_welcome() {
    local version mode=System purple='' rose='' amber='' bold='' reset=''
    read -r version < /etc/superagentos/version || return 0
    [[ -f /run/live/medium/live/SuperagentOS ]] && mode='Live installer'
    PS1='\u@\h \w\$ '
    if [[ -n ${TERM:-} && $TERM != dumb && ! -v NO_COLOR ]]; then
        purple=$'\e[95m' rose=$'\e[91m' amber=$'\e[93m' bold=$'\e[1m' reset=$'\e[0m'
        if [[ $TERM == *256color* || ${COLORTERM:-} == truecolor ]]; then
            purple=$'\e[38;5;135m' rose=$'\e[38;5;205m' amber=$'\e[38;5;214m'
        fi
        PS1="\[${rose}\]"'\u@\h'"\[${reset}\] \[${bold}\]"'\w'"\[${reset}\] \[${amber}\]>_\[${reset}\] "
    fi
    printf '\n'
    if [[ ${LANG:-} == *UTF-8* && ${TERM:-dumb} != dumb && ${COLUMNS:-80} -ge 80 ]]; then
        printf '%s\n' \
            "      ${purple}▄██${amber}▐█▄  ▪ ▀${reset}     ${bold}SuperagentOS${reset}  $version  /  $mode" \
            "     ${purple}▄██▀${amber} ▀██▄  ▪${reset}     The Agent Operating System for Autonomous Intelligence." \
            "    ${purple}▄██▀${rose} ▀█▄${amber}▀██▄${reset}" \
            "   ${rose}▄██▀  ▄█▀${amber}  ▀█${reset}      ${bold}saos info${reset}     Machine details" \
            "  ${rose}▄██▀ ${purple}▄▀${amber}  ▄▄▄▄▄${reset}      ${bold}cd /work${reset}      Agent workspace"
    else
        printf '  SuperagentOS %s  /  %s\n  saos info    cd /work\n' "$version" "$mode"
    fi
    if [[ $mode == 'Live installer' ]]; then
        printf '\n  Live changes are temporary. Inspect disks with saos disks.\n'
    fi
    printf '\n'
}
_saos_welcome
unset -f _saos_welcome
