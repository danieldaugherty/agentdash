#!/bin/sh
# Install the bundled Codex skills and hooks for the current user.
set -eu

case ${1-} in
    -h|--help)
        printf '%s\n' 'Usage: ./install.sh' 'Installs the AgentDash and Persevere skills and registers their Codex hooks.'
        exit 0
        ;;
esac
if [ "$#" -ne 0 ]; then
    printf '%s\n' 'Usage: ./install.sh' >&2
    exit 2
fi

physical_path() {
    (CDPATH= cd -P "$1" && pwd -P)
}

matches_link() {
    [ -L "$1" ] && [ -d "$1" ] && [ "$(physical_path "$1")" = "$2" ]
}

project_dir=$(physical_path "$(dirname "$0")")
user_dir="${HOME:?HOME must be set}"
bundled="$project_dir/.agents/skills"
destination="$user_dir/.agents/skills"

for skill in agentdash persevere; do
    source="$bundled/$skill"
    target="$destination/$skill"
    if [ ! -f "$source/SKILL.md" ]; then
        printf 'Missing bundled skill at %s.\n' "$source" >&2
        exit 1
    fi
    if { [ -e "$target" ] || [ -L "$target" ]; } && ! matches_link "$target" "$source"; then
        printf '%s already exists. Move it aside before installing this copy.\n' "$target" >&2
        exit 1
    fi
done

mkdir -p "$destination"
for skill in agentdash persevere; do
    source="$bundled/$skill"
    target="$destination/$skill"
    if matches_link "$target" "$source"; then
        printf 'Already installed %s\n' "$target"
    elif ln -s "$source" "$destination/"; then
        printf 'Installed %s\n' "$target"
    elif ! matches_link "$target" "$source"; then
        exit 1
    fi
done

python3 -B "$bundled/persevere/scripts/install_hooks.py" \
    "${CODEX_HOME:-$user_dir/.codex}/hooks.json" "$destination/persevere/scripts/review.py" \
    "$destination/agentdash/scripts/pause_hook.py"
