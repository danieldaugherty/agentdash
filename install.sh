#!/bin/sh
# Install the bundled Codex skills for the current user.
set -eu

case ${1-} in
    -h|--help)
        printf '%s\n' 'Usage: ./install.sh' 'Links $agentdash and $persevere into ~/.agents/skills.'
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

checkout=$(physical_path "$(dirname "$0")")
bundled="$checkout/.agents/skills"
destination="${HOME:?HOME must be set}/.agents/skills"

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
