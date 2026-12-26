# shellcheck shell=bash
# SPDX-License-Identifier: Apache-2.0
# Sourced at the end of the agent's .bashrc. Keep command channels silent.
[[ $- == *i* && -t 0 && -t 1 && -n ${SSH_TTY:-} && -z ${TMUX:-} && ! -e ~/.hushlogin ]] || return 0
shopt -q login_shell || return 0

_saos_welcome() {
    local version mode=System purple='' rose='' orange='' amber='' bold='' reset=''
    local locale=${LC_ALL:-${LC_CTYPE:-${LANG:-}}}
    read -r version < /etc/superagentos/version || return 0
    [[ -f /run/live/medium/live/SuperagentOS ]] && mode='Live installer'
    PS1='\u@\h \w\$ '
    if [[ ${TERM:-dumb} != dumb && ! -v NO_COLOR ]]; then
        bold=$'\e[1m' reset=$'\e[0m'
        if [[ ${COLORTERM:-} == truecolor || ${COLORTERM:-} == 24bit ]]; then
            purple=$'\e[38;2;143;57;246m' rose=$'\e[38;2;234;32;141m'
            orange=$'\e[38;2;255;85;60m' amber=$'\e[38;2;255;171;8m'
        elif [[ $TERM == *256color* ]]; then
            purple=$'\e[38;5;135m' rose=$'\e[38;5;205m' orange=$'\e[38;5;203m' amber=$'\e[38;5;214m'
        else
            purple=$'\e[35m' rose=$'\e[95m' orange=$'\e[91m' amber=$'\e[93m'
        fi
        PS1="\[${rose}\]"'\u@\h'"\[${reset}\] \[${bold}\]"'\w'"\[${reset}\] \[${amber}\]>_\[${reset}\] "
    fi

    local first='saos setup' hint='Choose optional tools'
    if [[ $mode == 'Live installer' ]]; then
        first='saos disks' hint='Inspect disks'
    fi
    printf '\n'
    if [[ ${locale,,} == *utf-8* || ${locale,,} == *utf8* ]] &&
        [[ ${TERM:-dumb} != dumb && ${COLUMNS:-80} -ge 80 ]]; then
        printf '%s\n' \
            "         ${rose}▄██▄${reset}          ${bold}SuperagentOS${reset}  $version  /  $mode" \
            "        ${rose}▄█▀${orange}▀█▄${reset}         The Agent Operating System for Recursive Intelligence." \
            "       ${purple}▄█▀${orange}  ▀█▄${reset}" \
            "      ${purple}▄█▀${rose} ▄▄${orange} ▀█▄${reset}       ${bold}$first${reset}          $hint" \
            "     ${purple}▄█▀${rose} ▄██▄${orange} ▀█▄${reset}      ${bold}saos space list${reset}     List projects" \
            "    ${purple}▄█▀${rose} ▄█▀▀█▄${amber} ▀█▄${reset}     ${bold}cd /work${reset}            Open Agent Space" \
            "    ${purple}▀  ▄█▀${rose}  ▀▀${amber}  ▀█▄${reset}    ${bold}saos ready --json${reset}   Check readiness" \
            "       ${purple}▀██${rose}███${orange}███${amber}██▀${reset}    ${bold}saos info${reset}           saos --help"
    else
        printf '  SuperagentOS %s  /  %s\n  saos info    cd /work\n  %s   saos space list\n' "$version" "$mode" "$first"
    fi
    if [[ $mode == 'Live installer' ]]; then
        printf '\n  Live changes are temporary.\n  Inspect disks with saos disks.\n'
    fi
    printf '\n'
}
_saos_welcome
unset -f _saos_welcome
