cmake_minimum_required(VERSION 3.16)
project(RapidFlowAPX VERSION 1.0.0 LANGUAGES CXX)

find_package(OpenSSL REQUIRED COMPONENTS Crypto)
include(GNUInstallDirs)
include(cmake/RapidFlowUpstream.cmake)

add_executable(rapidflow-apx
    src/cli/main.cpp
    src/cli/harness_runner.cpp
    src/cli/native_input.cpp
    src/typed_codec.cpp
    src/authoritative_graph.cpp
    src/tuple_sink.cpp
    src/transaction_manager.cpp
    src/query_plan.cpp
    src/frontier_order.cpp
    src/nlf_signatures.cpp
    src/nlf_index.cpp
    src/residual_nlf_state.cpp
    src/m2_event_engine.cpp
    src/streaming_engine.cpp
    src/query_orbit_plan.cpp
    src/if3/result_processor.cpp
    ${RAPIDFLOW_UPSTREAM_DIR}/graph/graph.cpp
    ${RAPIDFLOW_UPSTREAM_DIR}/utility/graphoperations.cpp
)
target_compile_features(rapidflow-apx PRIVATE cxx_std_17)
target_include_directories(rapidflow-apx PRIVATE
    include
    "${RAPIDFLOW_UPSTREAM_DIR}"
    "${RAPIDFLOW_UPSTREAM_DIR}/graph"
    "${RAPIDFLOW_UPSTREAM_DIR}/utility"
    "${RAPIDFLOW_UPSTREAM_DIR}/configuration"
)
target_link_libraries(rapidflow-apx PRIVATE OpenSSL::Crypto)

install(TARGETS rapidflow-apx RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}")
install(FILES README.md DESTINATION "${CMAKE_INSTALL_DOCDIR}")
install(FILES docs/ALGORITHM.md docs/DEPENDENCIES.md docs/PROVENANCE.md
              docs/RAPIDFLOW_LICENSE.txt docs/SOURCE_SHA256SUMS
        DESTINATION "${CMAKE_INSTALL_DOCDIR}/docs")
install(FILES cmake/rapidflow-upstream.sha256 DESTINATION "${CMAKE_INSTALL_DOCDIR}/cmake")
install(DIRECTORY examples DESTINATION "${CMAKE_INSTALL_DOCDIR}")

option(BUILD_TESTING "Enable the bounded release smoke test" OFF)
if(BUILD_TESTING)
    enable_testing()
    find_package(Python3 3.8 REQUIRED COMPONENTS Interpreter)
    add_test(NAME rapidflow-apx-smoke
             COMMAND "${Python3_EXECUTABLE}" "${PROJECT_SOURCE_DIR}/tests/smoke.py"
                     "$<TARGET_FILE:rapidflow-apx>" "${PROJECT_SOURCE_DIR}/examples/triangle.json")
    set_tests_properties(rapidflow-apx-smoke PROPERTIES TIMEOUT 25)
endif()
