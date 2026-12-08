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
# set aside first, and after the queries those on no list are put back as they were. An empty
# one is left where it is, since setting a variable to "" here unsets it. A configure can start
# two gits: git by name through PATH, and the git find_package(Git) names, which the fetched
# code starts. They differ where the finder is pointed elsewhere first: among others by
# GIT_EXECUTABLE in the cache or given with -D, by Git_ROOT, by GIT_ROOT where the policy
# CMP0144 is NEW, and by CMAKE_PREFIX_PATH or CMAKE_PROGRAM_PATH, each _ROOT and _PATH one as a
# CMake variable or one of the environment. Two gits of different versions list different
# names. So both are asked: git by name first and, once its list has been checked, the git the
# finder names; where the query by name does not run to an end, the finder's git alone. Every
# name on either list is unset. A git that starts but gives no valid list (it fails, prints
# nothing, prints a line that is not a variable name, or a list without GIT_DIR, which cannot be
# git's) stops the configure. So does a list query that does not finish (git killed by a signal,
# say), whether it went to a git the finder names that exists, or to git by name when git starts
# by name and the finder names no git that exists. Where git does not start by name and the
# finder names no file that exists, nothing at configure time can start one, so there is nothing
# to clear and the configure says so and goes on. Where git starts by name and the finder names
# a git, cached or given with -D, that does not exist, only the list by name is taken. A file
# the finder names that exists but cannot be run, not executable or a directory, stops it. The
# function's variables stay inside it. What can outlast it is only what the finder leaves: its
# cache entry, its imported target and its global properties, which nothing here links or names,
# and where it names a git, the fetched code's own find_package(Git) takes that one as found.
# Beyond those, no variable or flag of the configure's is set, so nothing reaches a compile or
# link line.
#
# The helper's finder looks where the fetched code's will, so that it names the git the fetched
# code would be given without the helper. Both search Git_ROOT, as policy CMP0074 has it from
# CMake 3.12. GIT_ROOT is searched only where CMP0144, of CMake 3.27, is NEW, and the two
# fetched libraries that start git ask for older policy versions (the benchmark library
# 3.13...3.22, mimalloc 3.18). There CMP0144 is not set, and their finders do not search
# GIT_ROOT, unless CMAKE_POLICY_DEFAULT_CMP0144 or CMAKE_POLICY_VERSION_MINIMUM sets it. So the
# helper's finder runs under policy version 3.18, as mimalloc's does, and where CMP0144 is NEW
# there, the GIT_ROOT of the environment, set aside, is given to it as a variable of the
# function's, after any GIT_ROOT variable and the environment's Git_ROOT: the order the fetched
# code's finder searches them in. The helper starts no git with GIT_ROOT set. Code of this
# project's own that called find_package(Git) under its own policies would search GIT_ROOT
# where the helper's finder does not; none does.
#
# Two known limits. The policy version is written here, so a new pin of either library that asks
# for 3.27 or later, under which its finder searches GIT_ROOT, needs it changed; the configure
# of scripts/test_git_env.py with GIT_ROOT, no git and CMP0144 left unset fails until it is.
# And the include sits after project(), because before it CMake's finder does not yet search
# the system's folders and could miss a git the fetched code later finds. So the compiler
# probes project() runs are started before the clearing, and they start no git with the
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
  # CMP0144 as the fetched code's finder has it, and GIT_ROOT where that finder searches it.
  cmake_policy(PUSH)
  cmake_policy(VERSION 3.18)
  cmake_policy(GET CMP0144 upper_root)
  cmake_policy(POP)
  if(upper_root STREQUAL "NEW" AND "GIT_ROOT" IN_LIST aside)
    file(TO_CMAKE_PATH "$ENV{Git_ROOT}" env_root)
    file(TO_CMAKE_PATH "${value_GIT_ROOT}" aside_root)
    set(GIT_ROOT ${GIT_ROOT} ${env_root} ${aside_root})
  endif()
  set(git git)
  set(finder_asked FALSE)
  execute_process(COMMAND git rev-parse --local-env-vars
    RESULT_VARIABLE status OUTPUT_VARIABLE names ERROR_VARIABLE said)
  if(NOT status MATCHES "^[0-9]+$")
    # The query did not run to an end by name. A file the finder names that exists is taken as
    # a git that starts, and so is git by name where `git --version` starts: for those it is a
    # stop, not "no git".
    set(finder_asked TRUE)
    cmake_policy(PUSH)
    cmake_policy(VERSION 3.18)
    find_package(Git QUIET)
    cmake_policy(POP)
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
  # Each git asked, its answer checked in turn: git by name, then the git the finder names.
  set(listed "")
  while(TRUE)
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
    string(REPLACE ";" "\;" names "${names}")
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
    list(APPEND listed ${names})
    if(finder_asked)
      break()
    endif()
    # git by name gave its list. The git the finder names, which the fetched code starts, may
    # be another one, with another list, and is asked too.
    set(finder_asked TRUE)
    cmake_policy(PUSH)
    cmake_policy(VERSION 3.18)
    find_package(Git QUIET)
    cmake_policy(POP)
    if(NOT GIT_EXECUTABLE OR NOT EXISTS "${GIT_EXECUTABLE}")
      break()
    endif()
    set(git "${GIT_EXECUTABLE}")
    execute_process(COMMAND "${git}" rev-parse --local-env-vars
      RESULT_VARIABLE status OUTPUT_VARIABLE names ERROR_VARIABLE said)
    if(NOT status MATCHES "^[0-9]+$")
      message(FATAL_ERROR "git environment: `${git} rev-parse --local-env-vars` could not be "
        "started or did not run to an end (${status}), so the list of the git the finder names "
        "could not be had and nothing was cleared")
    endif()
  endwhile()
  # Every name on either list.
  set(names "${listed}")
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
