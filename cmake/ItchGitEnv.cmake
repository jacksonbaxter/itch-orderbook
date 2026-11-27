# git's repository-location variables, cleared from the configure's environment. git exports
# GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and the rest of what `git rev-parse --local-env-vars`
# lists to its hooks and to the commands of `git rebase --exec`, and a configure started from
# one passes them to every process it starts.
#
# The fetched code is unchanged: the clearing sits before the dependencies because the fetched
# libraries start git at configure time and cannot be edited, being pinned by hash.
#
# The list is git's own, read here, and each variable on it is unset, which every process the
# configure starts then inherits. git is asked with no GIT_ variable that has a value: each is
# set aside first, and after the query those not on the list are put back as they were. An
# empty one is left where it is, since setting a variable to "" here unsets it. git is asked by
# name through PATH and, where that query does not run to an end, through the git
# find_package(Git) names: the two ways a configure can reach it. A git that starts but gives
# no valid list (it fails, prints nothing, prints a line that is not a variable name, or a list
# without GIT_DIR, which cannot be git's) stops the configure. So does a list query that does
# not finish (git killed by a signal, say), whether it went to a git the finder names that
# exists, or to git by name when git starts by name and the finder names no git that exists.
# Where git does not start by name and the finder names no file that exists, nothing at
# configure time can start one, so there is nothing to clear and the configure says so and goes
# on, as it does when the finder names a git, cached or given with -D, that does not exist; a
# file it names that exists but cannot be run, not executable or a directory, stops it. The
# function's variables stay inside it. What can outlast it is only what the finder leaves, and
# only where the query by name does not run to an end, as where no git starts by name: its
# cache entry, its imported target and its global properties, which nothing here links or
# names. No variable or flag of the configure's is set, so nothing reaches a compile or link
# line.
#
# The one known limit: the include sits after project(), because before it CMake's finder does
# not yet search the system's folders and could miss a git the fetched code later finds. So the
# compiler probes project() runs are started before the clearing, and they start no git with the
# toolchains this project names (an Emscripten checkout that is itself a git work tree would
# start git, which with a hook's variables reads the caller's repository). scripts/git_env.py
# and scripts/git_env.sh do the same for Python and shell, and scripts/test_git_env.py holds
# each to it.

function(itch_clear_git_env)
  execute_process(COMMAND "${CMAKE_COMMAND}" -E environment OUTPUT_VARIABLE held)
  string(REGEX MATCHALL "\nGIT_[A-Za-z0-9_]*=" held "\n${held}")
  set(aside "")
  foreach(entry IN LISTS held)
    string(REGEX REPLACE "^\n(GIT_[A-Za-z0-9_]*)=$" "\\1" name "${entry}")
    if(NOT "$ENV{${name}}" STREQUAL "" AND NOT name IN_LIST aside)
      set(value_${name} "$ENV{${name}}")
      list(APPEND aside "${name}")
      unset(ENV{${name}})
    endif()
  endforeach()
  set(git git)
  execute_process(COMMAND git rev-parse --local-env-vars
    RESULT_VARIABLE status OUTPUT_VARIABLE names ERROR_VARIABLE said)
  if(NOT status MATCHES "^[0-9]+$")
    # The query did not run to an end by name. A file the finder names that exists is taken as
    # a git that starts, and so is git by name where `git --version` starts: for those it is a
    # stop, not "no git".
    find_package(Git QUIET)
    if(GIT_EXECUTABLE AND EXISTS "${GIT_EXECUTABLE}")
      set(git "${GIT_EXECUTABLE}")
      execute_process(COMMAND "${git}" rev-parse --local-env-vars
        RESULT_VARIABLE status OUTPUT_VARIABLE names ERROR_VARIABLE said)
      if(NOT status MATCHES "^[0-9]+$")
        message(FATAL_ERROR "git environment: `${git} rev-parse --local-env-vars` could not be "
          "started or did not run to an end (${status}), so git's list of its "
          "repository-location variables could not be had and nothing was cleared")
      endif()
    else()
      execute_process(COMMAND git --version RESULT_VARIABLE started OUTPUT_QUIET ERROR_QUIET)
      if(started MATCHES "^[0-9]+$")
        message(FATAL_ERROR "git environment: git starts by name, but `git rev-parse "
          "--local-env-vars` could not be started or did not run to an end (${status}), so git's "
          "list of its repository-location variables could not be had and nothing was cleared")
      endif()
      foreach(name IN LISTS aside)
        set(ENV{${name}} "${value_${name}}")
      endforeach()
      message(STATUS "git environment: no git can be started (${status}), so nothing at "
        "configure time can start one and there is nothing to clear")
      return()
    endif()
  endif()
  set(query "`${git} rev-parse --local-env-vars`")
  if(NOT status STREQUAL "0")
    string(STRIP "${said}" said)
    message(FATAL_ERROR "git environment: ${query} failed (${status}) ${said}, so git's "
      "repository-location variables cannot be cleared")
  endif()
  if(names STREQUAL "")
    message(FATAL_ERROR "git environment: ${query} printed nothing, which is not git's list, "
      "so nothing was cleared")
  endif()
  string(REGEX REPLACE "\n$" "" names "${names}")
  if(names STREQUAL "" OR names MATCHES "^\n|\n\n|\n$")
    message(FATAL_ERROR "git environment: ${query} printed an empty line, which is not a "
      "variable name, so nothing was cleared")
  endif()
  string(REPLACE ";" "\\;" names "${names}")
  string(REPLACE "\n" ";" names "${names}")
  foreach(name IN LISTS names)
    if(NOT name MATCHES "^[A-Za-z_][A-Za-z0-9_]*$")
      message(FATAL_ERROR "git environment: ${query} printed '${name}', which is not a "
        "variable name, so nothing was cleared")
    endif()
  endforeach()
  if(NOT "GIT_DIR" IN_LIST names)
    message(FATAL_ERROR "git environment: ${query} printed a list without GIT_DIR, which "
      "cannot be git's, so nothing was cleared")
  endif()
  foreach(name IN LISTS names)
    unset(ENV{${name}})
  endforeach()
  foreach(name IN LISTS aside)
    if(NOT name IN_LIST names)
      set(ENV{${name}} "${value_${name}}")
    endif()
  endforeach()
endfunction()

itch_clear_git_env()
