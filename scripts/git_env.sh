# shellcheck shell=bash
# Sourced, not run. git exports GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and the rest of the
# variables `git rev-parse --local-env-vars` lists to its hooks and to the commands of
# `git rebase --exec`. A script started from one would run its own git commands, and every
# tool it starts would run theirs, against the caller's repository and not this tree.
# git_env_clear unsets them for the script and so for everything it starts. The list is git's
# own, read at run time; the query runs with no GIT_ variable at all. When git cannot give the
# list (no git, a failed query, an empty answer, a line that is not a variable name, or a list
# without GIT_DIR, which cannot be git's), it says why and returns 1 with nothing cleared, and
# the caller stops before anything else runs. The script has no set -e, so each step is checked:
#
#     source scripts/git_env.sh || { echo "...: scripts/git_env.sh could not be read" >&2; exit 2; }
#     git_env_clear || exit 2
#
# scripts/git_env.py does the same for Python and cmake/ItchGitEnv.cmake for a configure;
# scripts/test_git_env.py holds every place that starts git to them.

git_env_clear() {
  local names name found=0 status
  if ! command -v git >/dev/null 2>&1; then
    echo "git_env: git was not found on PATH, so git's repository-location variables cannot be" \
      "listed or cleared" >&2
    return 1
  fi
  # ${!GIT_*} is every variable whose name starts GIT_, which bash 3.2 expands too.
  names=$(
    for name in ${!GIT_*}; do
      unset -v "$name"
    done
    command git rev-parse --local-env-vars
  )
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "git_env: \`git rev-parse --local-env-vars\` exited $status, so nothing was cleared" >&2
    return 1
  fi
  if [ -z "$names" ]; then
    echo "git_env: \`git rev-parse --local-env-vars\` printed nothing, which is not git's list," \
      "so nothing was cleared" >&2
    return 1
  fi
  while IFS= read -r name; do
    case $name in
      '' | [![:alpha:]_]* | *[![:alnum:]_]*)
        echo "git_env: \`git rev-parse --local-env-vars\` printed '$name', which is not a" \
          "variable name, so nothing was cleared" >&2
        return 1
        ;;
      GIT_DIR) found=1 ;;
    esac
  done <<<"$names"
  if [ "$found" -ne 1 ]; then
    echo "git_env: \`git rev-parse --local-env-vars\` printed a list without GIT_DIR, which" \
      "cannot be git's, so nothing was cleared" >&2
    return 1
  fi
  while IFS= read -r name; do
    unset -v "$name" || { echo "git_env: $name could not be unset" >&2; return 1; }
    if [ -n "${!name+set}" ]; then
      echo "git_env: $name is still set" >&2
      return 1
    fi
  done <<<"$names"
}
