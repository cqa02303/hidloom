#!/bin/sh
# Run on the build host, including when the old E6 lacks update commands.
set -eu
usage() {
    echo "usage: $0 prepare|complete|cancel|run --host USER@HOST --confirm-source FULL_SHA [-- COMMAND ...]" >&2
    exit 2
}

[ "$#" -ge 5 ] || usage
action=$1
shift
host=
source_sha=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --host) [ -z "$host" ] && [ "$#" -ge 2 ] || usage; host=$2; shift 2 ;;
        --confirm-source) [ -z "$source_sha" ] && [ "$#" -ge 2 ] || usage; source_sha=$2; shift 2 ;;
        --) shift; break ;;
        *) usage ;;
    esac
done
case "$host" in ''|-*|*[!a-zA-Z0-9@._:-]*) usage ;; esac
case "$source_sha" in ''|*[!a-f0-9]*) usage ;; esac
[ "${#source_sha}" -eq 40 ] || usage
case "$action" in
    prepare|complete|cancel) [ "$#" -eq 0 ] || usage ;;
    run) [ "$#" -gt 0 ] || usage ;;
    *) usage ;;
esac

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
controller="$here/../tools/rpi_os_early_boot_control.py"
remote_phase() {
    ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes "$host" \
        "sudo -n /usr/bin/python3 -I -B - $1-update --confirm-source $source_sha" < "$controller"
}
complete() {
    # No --smoke: the update gate must not inject keys or change output targets.
    "$here/deploy_deb_verify.sh" --host "$host" --profile keyboard-ver1
    remote_phase complete
}
case "$action" in
    prepare|cancel) remote_phase "$action" ;;
    complete) complete ;;
    run)
        remote_phase prepare
        "$@"
        complete
        ;;
esac
