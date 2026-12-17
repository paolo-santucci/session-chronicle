# Bash completion for install-local.sh and podman-install.sh. Source it:
#   source /path/to/session-chronicle/scripts/podman-completion.bash
# Container names are those of the running containers.

_session_chronicle_install() {
    local cur="${COMP_WORDS[COMP_CWORD]}" prev="${COMP_WORDS[COMP_CWORD - 1]}"
    local script="${COMP_WORDS[0]##*/}" index word positionals=0 container_given=0
    # "=" is a word break, so --container=name arrives as three words.
    if [[ "$cur" == "=" ]]; then
        cur="" prev="${COMP_WORDS[COMP_CWORD - 1]}"
    elif [[ "$prev" == "=" ]]; then
        prev="${COMP_WORDS[COMP_CWORD - 2]}"
    fi
    for ((index = 1; index < COMP_CWORD; index++)); do
        word="${COMP_WORDS[index]}"
        case "$word" in
            --container) container_given=1; ((index++)) ;;
            --source|--user|--bun|--harness) ((index++)) ;;
            -*|=|:) ;;
            *) ((positionals++)) ;;
        esac
    done

    COMPREPLY=()
    local names flags="--harness --source --user --bun --global --force --help"
    case "$prev" in
        --container|--source) ;;
        --user|--bun) return ;;
        --harness) mapfile -t COMPREPLY < <(compgen -W "opencode claudecode" -- "$cur"); return ;;
        *)
            if [[ "$cur" == -* ]]; then
                [[ "$script" == install-local.sh ]] && flags="--container $flags"
                mapfile -t COMPREPLY < <(compgen -W "$flags" -- "$cur")
                return
            fi
            if [[ "$script" != podman-install.sh ]] || ((positionals > 0)); then
                # Only a local install takes a host directory.
                [[ "$script" == install-local.sh ]] && ((!container_given)) && compopt -o dirnames
                return
            fi
            ;;
    esac
    names="$(podman ps --format '{{.Names}}' 2>/dev/null)" || return
    mapfile -t COMPREPLY < <(compgen -W "$names" -- "$cur")
    if [[ "$prev" == --source ]]; then
        COMPREPLY=("${COMPREPLY[@]/%/:}")
        compopt -o nospace
    fi
}
complete -F _session_chronicle_install install-local.sh podman-install.sh
