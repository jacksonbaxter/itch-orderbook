# The acceptance tests: what the parser and the book must do, checked from the outside.
itch_add_test(test_wire_round_trip test_wire_round_trip.cpp)

if(NOT ITCH_BUILD_TOOLS)
  return()
endif()

# itch_oracle built on a book with one line deleted, which test_planted_bug.py must catch: when
# an order leaves the middle of a queue, the order behind it keeps pointing at the one gone. If
# book.hpp no longer holds the line, the copy is a sound book and test_planted_bug.py fails.
set(book "${PROJECT_SOURCE_DIR}/include/itch/book.hpp")
set(bug "orders_[order.newer].older = order.older;")
set(planted "${CMAKE_CURRENT_BINARY_DIR}/planted")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${book}")
file(READ "${book}" text)
string(REPLACE "${bug}" "" text "${text}")
file(CONFIGURE OUTPUT "${planted}/itch/book.hpp" CONTENT "${text}" @ONLY)
add_executable(itch_oracle_planted "${PROJECT_SOURCE_DIR}/tools/itch_oracle.cpp")
target_include_directories(itch_oracle_planted BEFORE PRIVATE "${planted}")
target_include_directories(itch_oracle_planted PRIVATE "${PROJECT_SOURCE_DIR}/tests")
target_link_libraries(itch_oracle_planted PRIVATE itch_parser)

# A sanitizer or debug build runs many times slower, so it replays shorter sessions.
set(messages 10000)
if(CMAKE_BUILD_TYPE STREQUAL "Release")
  set(messages 60000)
endif()
foreach(test_and_program IN ITEMS "test_books_agree itch_oracle" "test_planted_bug itch_oracle_planted")
  separate_arguments(test_and_program)
  list(GET test_and_program 0 test)
  list(GET test_and_program 1 program)
  add_test(NAME ${test}
    COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/${test}.py"
            "$<TARGET_FILE:${program}>" ${messages})
  set_tests_properties(${test} PROPERTIES LABELS unit)
endforeach()
