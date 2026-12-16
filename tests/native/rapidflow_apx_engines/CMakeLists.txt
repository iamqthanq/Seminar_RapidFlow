cmake_minimum_required(VERSION 3.16)
project(rapidflow_apx_engines CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(RAPIDFLOW_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../../baselines/rapidflow/source")
set(RAPIDFLOW_APX_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../../extensions/rapidflow_apx")

include_directories(
    "${CMAKE_CURRENT_SOURCE_DIR}/src"
    "${RAPIDFLOW_APX_DIR}/include"
    "${RAPIDFLOW_SOURCE_DIR}"
    "${RAPIDFLOW_SOURCE_DIR}/graph"
    "${RAPIDFLOW_SOURCE_DIR}/utility"
    "${RAPIDFLOW_SOURCE_DIR}/configuration"
)

# Add foundation library subdirectory
add_subdirectory("${RAPIDFLOW_APX_DIR}" "${CMAKE_CURRENT_BINARY_DIR}/rapidflow_apx_lib")

find_package(OpenSSL REQUIRED COMPONENTS Crypto)

add_executable(rapidflow_apx_native
    src/main.cpp
    src/harness_runner.cpp
    src/native_input.cpp
    src/measurement_seam_tests.cpp
    src/p4b_tests.cpp
    src/residual_tests.cpp
    src/neighbor_buffer_tests.cpp
)

target_link_libraries(rapidflow_apx_native PRIVATE rapidflow_apx_foundation OpenSSL::Crypto)
target_compile_options(rapidflow_apx_native PRIVATE -O3 -Wall -Wextra)
target_compile_definitions(rapidflow_apx_native PRIVATE APX_TEST_ACCESS=1)

add_executable(rapidflow_apx_json_strings src/json_string_tests.cpp)
target_include_directories(rapidflow_apx_json_strings PRIVATE ../../../extensions/rapidflow_apx/include)
target_compile_options(rapidflow_apx_json_strings PRIVATE -Wall -Wextra)

add_executable(rapidflow_apx_r21_resource_witness
    src/r21_resource_witness.cpp
    src/harness_runner.cpp
    src/native_input.cpp
    src/p4b_tests.cpp
)
target_link_libraries(rapidflow_apx_r21_resource_witness PRIVATE rapidflow_apx_foundation OpenSSL::Crypto)
target_compile_options(rapidflow_apx_r21_resource_witness PRIVATE -O3 -Wall -Wextra)
target_compile_definitions(rapidflow_apx_r21_resource_witness PRIVATE APX_TEST_ACCESS=1)

add_executable(rapidflow_apx_orbit_tests src/query_orbit_tests.cpp)
target_link_libraries(rapidflow_apx_orbit_tests PRIVATE rapidflow_apx_foundation)
target_compile_options(rapidflow_apx_orbit_tests PRIVATE -Wall -Wextra)

# Link shared runtime objects directly. The fault variant is the only orbit implementation here.
add_executable(rapidflow_apx_orbit_fault_tests src/query_orbit_tests.cpp "${RAPIDFLOW_APX_DIR}/src/query_orbit_plan.cpp")
target_link_libraries(rapidflow_apx_orbit_fault_tests PRIVATE rapidflow_apx_core_objects rapidflow_apx_engine_objects)
target_compile_definitions(rapidflow_apx_orbit_fault_tests PRIVATE APX_ORBIT_TEST_ACCESS=1)
target_compile_options(rapidflow_apx_orbit_fault_tests PRIVATE -Wall -Wextra)

foreach(target rapidflow_apx_orbit_tests rapidflow_apx_orbit_fault_tests)
    target_link_options(${target} PRIVATE "LINKER:-Map,${CMAKE_CURRENT_BINARY_DIR}/${target}.map")
endforeach()

add_executable(rapidflow_apx_dm_b_tests src/dm_b_tests.cpp src/harness_runner.cpp src/native_input.cpp src/p4b_tests.cpp)
target_link_libraries(rapidflow_apx_dm_b_tests PRIVATE rapidflow_apx_foundation OpenSSL::Crypto)

add_executable(rapidflow_apx_dm_b_fault_tests
    src/dm_b_tests.cpp src/dm_b_fault_tests.cpp src/harness_runner.cpp src/native_input.cpp src/p4b_tests.cpp
    "${RAPIDFLOW_APX_DIR}/src/m2_event_engine.cpp"
    "${RAPIDFLOW_APX_DIR}/src/streaming_engine.cpp"
    "${RAPIDFLOW_APX_DIR}/src/query_orbit_plan.cpp"
)
target_compile_definitions(rapidflow_apx_dm_b_fault_tests PRIVATE APX_DM_B_TEST_ACCESS=1 APX_ORBIT_TEST_ACCESS=1)
target_link_libraries(rapidflow_apx_dm_b_fault_tests PRIVATE rapidflow_apx_core_objects OpenSSL::Crypto)
foreach(target rapidflow_apx_native rapidflow_apx_dm_b_tests rapidflow_apx_dm_b_fault_tests)
    target_link_options(${target} PRIVATE "LINKER:-Map,${CMAKE_CURRENT_BINARY_DIR}/${target}.map")
endforeach()

# Only this test binary links the isolated static-frontier fault build.
add_executable(rapidflow_apx_frontier_tests
    src/frontier_order_tests.cpp src/harness_runner.cpp src/native_input.cpp src/p4b_tests.cpp
    "${RAPIDFLOW_APX_DIR}/src/frontier_order.cpp")
target_compile_definitions(rapidflow_apx_frontier_tests PRIVATE APX_FRONTIER_TEST_ACCESS=1)
target_link_libraries(rapidflow_apx_frontier_tests PRIVATE rapidflow_apx_foundation OpenSSL::Crypto)

add_executable(rapidflow_apx_order_c_tests
    src/order_c_tests.cpp src/harness_runner.cpp src/native_input.cpp src/p4b_tests.cpp)
target_link_libraries(rapidflow_apx_order_c_tests PRIVATE rapidflow_apx_foundation OpenSSL::Crypto)

add_executable(rapidflow_apx_fcm_work_tests src/fcm_work_tests.cpp)
target_link_libraries(rapidflow_apx_fcm_work_tests PRIVATE rapidflow_apx_foundation)
