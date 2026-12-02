cmake_minimum_required(VERSION 3.16)
project(rapidflow_apx_foundation CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

set(RAPIDFLOW_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../baselines/rapidflow/source")

if(NOT EXISTS "${RAPIDFLOW_SOURCE_DIR}/graph/graph.h")
    message(FATAL_ERROR "RapidFlow source not found at ${RAPIDFLOW_SOURCE_DIR}")
endif()

include_directories(
    "${CMAKE_CURRENT_SOURCE_DIR}/include"
    "${RAPIDFLOW_SOURCE_DIR}"
    "${RAPIDFLOW_SOURCE_DIR}/graph"
    "${RAPIDFLOW_SOURCE_DIR}/utility"
    "${RAPIDFLOW_SOURCE_DIR}/configuration"
)

if(NOT TARGET if3)
    add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../../shared/if3" "${CMAKE_CURRENT_BINARY_DIR}/if3")
endif()

set(FOUNDATION_SRCS
    src/typed_codec.cpp
    src/authoritative_graph.cpp
    src/tuple_sink.cpp
    src/transaction_manager.cpp
    src/micro_matcher.cpp
    src/query_plan.cpp
    src/frontier_order.cpp
    src/nlf_signatures.cpp
    src/nlf_index.cpp
    src/residual_nlf_state.cpp
    src/m1_enum_engine.cpp
    "${RAPIDFLOW_SOURCE_DIR}/graph/graph.cpp"
    "${RAPIDFLOW_SOURCE_DIR}/utility/graphoperations.cpp"
)

# Share the unchanged runtime objects with the isolated orbit fault target.
add_library(rapidflow_apx_core_objects OBJECT ${FOUNDATION_SRCS})
add_library(rapidflow_apx_engine_objects OBJECT src/m2_event_engine.cpp src/streaming_engine.cpp)
add_library(rapidflow_apx_foundation STATIC src/query_orbit_plan.cpp)
target_link_libraries(rapidflow_apx_core_objects PUBLIC if3::if3)
target_link_libraries(rapidflow_apx_engine_objects PUBLIC if3::if3)
target_link_libraries(rapidflow_apx_foundation PUBLIC if3::if3 PRIVATE rapidflow_apx_core_objects rapidflow_apx_engine_objects)

target_compile_options(rapidflow_apx_core_objects PRIVATE -O3 -Wall -Wextra)
target_compile_options(rapidflow_apx_engine_objects PRIVATE -O3 -Wall -Wextra)
target_compile_options(rapidflow_apx_foundation PRIVATE -O3 -Wall -Wextra)

option(APX_RESIDUAL_TEST_TRACE "Compile bounded residual DFS verification hooks" OFF)
if(APX_RESIDUAL_TEST_TRACE)
    target_compile_definitions(rapidflow_apx_core_objects PUBLIC APX_RESIDUAL_TEST_TRACE)
    target_compile_definitions(rapidflow_apx_engine_objects PUBLIC APX_RESIDUAL_TEST_TRACE)
    target_compile_definitions(rapidflow_apx_foundation PUBLIC APX_RESIDUAL_TEST_TRACE)
endif()

option(APX_NEIGHBOR_TEST_TRACE "Compile bounded neighbor-buffer trace and fault hooks" OFF)
if(APX_NEIGHBOR_TEST_TRACE)
    target_compile_definitions(rapidflow_apx_core_objects PUBLIC APX_NEIGHBOR_TEST_TRACE)
    target_compile_definitions(rapidflow_apx_engine_objects PUBLIC APX_NEIGHBOR_TEST_TRACE)
    target_compile_definitions(rapidflow_apx_foundation PUBLIC APX_NEIGHBOR_TEST_TRACE)
endif()
