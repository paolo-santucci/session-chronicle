#!/usr/bin/env bash
# Run install-local.sh inside a Podman container from the host.
# Host requirements: bash, tar, podman. Target requirements: bash, tar and python3.
# Without bun there, fetch-bun.py downloads it into a temporary directory.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
# Must match the release-input allowlist in install-local.sh.
RELEASE_INPUTS=(index.ts package.json bun.lock tsconfig.json README.md plugin.yaml adapters scripts skill command skills schemas)

usage() {
    cat <<'EOF'
Usage: podman-install.sh [options] <container> <project-dir> [--force]
       podman-install.sh [options] <container> --global [--force]

Streams the release inputs into <container> and runs install-local.sh there, so
dependencies are resolved for the container and messages show its paths.
Nothing is installed on the host; the temporary copy is removed afterwards.

Options:
  --source CONTAINER:PATH  take Session Chronicle from PATH inside CONTAINER
                           (default: this checkout on the host)
  --harness NAME           opencode (default) or claudecode (experimental, no bun)
  --user USER              run as USER inside the container (podman exec --user)
  --bun PATH               bun inside the container (default: the login shell's
                           bun, ~/.bun/bin/bun, the exec PATH's bun, else a
                           pinned download that is removed afterwards)
  --help                   show this help

<project-dir> is an absolute path inside <container>.

Examples:
  podman-install.sh ansel-dev /home/ansel-dev/ansel
  podman-install.sh --source any-dev:/home/any-dev/session-chronicle ansel-dev --global
EOF
}

fail() { printf 'podman-install: %s\n' "$*" >&2; exit 2; }

source_spec="" user="" bun="" harness="opencode" global=0 arguments=() installer_flags=()
while (($#)); do
    case "$1" in
        --source) (($# >= 2)) || fail "--source needs CONTAINER:PATH"; source_spec="$2"; shift 2 ;;
        --source=*) source_spec="${1#*=}"; shift ;;
        --user) (($# >= 2)) || fail "--user needs a value"; user="$2"; shift 2 ;;
        --user=*) user="${1#*=}"; shift ;;
        --harness) (($# >= 2)) || fail "--harness needs a value"; harness="$2"; shift 2 ;;
        --harness=*) harness="${1#*=}"; shift ;;
        --bun) (($# >= 2)) || fail "--bun needs a value"; bun="$2"; shift 2 ;;
        --bun=*) bun="${1#*=}"; shift ;;
        --global) global=1; installer_flags+=("$1"); shift ;;
        --force) installer_flags+=("$1"); shift ;;
        -h|--help) usage; exit 0 ;;
        -*) fail "unknown option $1 (see --help)" ;;
        *) arguments+=("$1"); shift ;;
    esac
done
((${#arguments[@]} == 2 - global)) || { usage >&2; exit 2; }
container="${arguments[0]}"
case "$harness" in opencode|claudecode) ;; *) fail "--harness must be opencode or claudecode" ;; esac
installer_flags+=(--harness "$harness")
if ((!global)); then
    [[ "${arguments[1]}" == /* ]] || fail "<project-dir> must be an absolute path inside the container"
    installer_flags+=("${arguments[1]}")
fi

command -v podman >/dev/null || fail "podman not found on this host"
command -v tar >/dev/null || fail "tar not found on this host"

require_running() {
    podman container exists "$1" || fail "container '$1' does not exist"
    [[ "$(podman container inspect --format '{{.State.Running}}' "$1")" == "true" ]] \
        || fail "container '$1' is not running (podman start $1)"
}
require_running "$container"

if [[ -n "$source_spec" ]]; then
    source_container="${source_spec%%:*}" source_path="${source_spec#*:}"
    [[ "$source_spec" == *:* && -n "$source_container" && "$source_path" == /* ]] \
        || fail "--source must be CONTAINER:/absolute/path"
    require_running "$source_container"
fi

# Symlinks travel as symlinks, so install-local.sh still gets to refuse them.
# shellcheck disable=SC2016
stream_script='
set -eu
cd "$1"; shift
[ -f scripts/install-local.sh ] || { echo "podman-install: Session Chronicle not found at $PWD" >&2; exit 3; }
for item in "$@"; do
    shift
    if [ -e "$item" ] || [ -L "$item" ]; then set -- "$@" "$item"; fi
done
tar --exclude=__pycache__ --exclude=node_modules -cf - "$@"
'

stream_release() {
    if [[ -n "$source_spec" ]]; then
        podman exec "$source_container" sh -c "$stream_script" sh "$source_path" "${RELEASE_INPUTS[@]}"
    else
        sh -c "$stream_script" sh "$ROOT" "${RELEASE_INPUTS[@]}"
    fi
}

# Prints the work directory, then the PATH prefix that makes bun and python3 visible.
# shellcheck disable=SC2016
prepare_script='
set -eu
requested="$1" harness="$2"
login() { sh -lc "command -v $1" </dev/null 2>/dev/null | tail -n 1 || true; }
work="$(mktemp -d "${TMPDIR:-/tmp}/chronicle-run.XXXXXX")"
trap "rm -rf \"\$work\"" EXIT
mkdir "$work/src" "$work/bin"
tar -C "$work/src" -xf -

python="$(command -v python3 || login python3)"
[ -n "$python" ] || { echo "podman-install: python3 not found in the container" >&2; exit 3; }
command -v bash >/dev/null 2>&1 || { echo "podman-install: bash not found in the container" >&2; exit 3; }

if [ "$harness" = claudecode ]; then
    bun=""
elif [ -n "$requested" ]; then
    [ -x "$requested" ] || { echo "podman-install: $requested is not executable in the container" >&2; exit 3; }
    bun="$requested"
else
    bun="$(login bun)"
    [ -x "$bun" ] || bun="$HOME/.bun/bin/bun"
    [ -x "$bun" ] || bun="$(command -v bun || true)"
fi
if [ -z "$bun" ] && [ "$harness" != claudecode ]; then
    bun="$work/bun"
    "$python" -I "$work/src/scripts/fetch-bun.py" "$bun" || exit 3
fi
[ -z "$bun" ] || ln -s "$bun" "$work/bin/bun"
ln -s "$python" "$work/bin/python3"
trap - EXIT
printf "%s\n" "$work"
'

exec_options=(--interactive)
[[ -n "$user" ]] && exec_options+=(--user "$user")

work="$(stream_release | podman exec "${exec_options[@]}" "$container" sh -c "$prepare_script" sh "$bun" "$harness")" \
    || fail "could not prepare Session Chronicle inside '$container'"
[[ "$work" == /*/chronicle-run.* ]] || fail "unexpected preparation output '$work'"

# shellcheck disable=SC2317,SC2329
cleanup() { podman exec ${user:+--user "$user"} "$container" rm -rf -- "$work" >/dev/null 2>&1 || true; }
trap cleanup EXIT

run_options=()
[[ -n "$user" ]] && run_options+=(--user "$user")
# A terminal lets Ctrl-C reach the installer, which then rolls back.
if [[ -t 0 && -t 1 ]]; then
    run_options+=(--interactive --tty --env "TERM=${TERM:-xterm}")
fi

# shellcheck disable=SC2016
run_script='work="$1"; shift; PATH="$work/bin:$PATH" BUN_INSTALL_CACHE_DIR="$work/bun-cache" exec bash "$work/src/scripts/install-local.sh" "$@"'

set +e
podman exec "${run_options[@]}" "$container" sh -c "$run_script" sh "$work" "${installer_flags[@]}"
status=$?
set -e
exit "$status"
