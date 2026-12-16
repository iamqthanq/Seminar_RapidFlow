cmake_minimum_required(VERSION 3.16)
project(RapidFlowAPX VERSION 1.0.0 LANGUAGES CXX)

find_package(OpenSSL REQUIRED COMPONENTS Crypto)
include(GNUInstallDirs)

set(apx extensions/rapidflow_apx)
set(native tests/native/rapidflow_apx_engines/src)
set(upstream baselines/rapidflow/source)

add_executable(rapidflow-apx
    ${native}/main.cpp
    ${native}/harness_runner.cpp
    ${native}/native_input.cpp
    ${apx}/src/typed_codec.cpp
    ${apx}/src/authoritative_graph.cpp
    ${apx}/src/tuple_sink.cpp
    ${apx}/src/transaction_manager.cpp
    ${apx}/src/query_plan.cpp
    ${apx}/src/frontier_order.cpp
    ${apx}/src/nlf_signatures.cpp
    ${apx}/src/nlf_index.cpp
    ${apx}/src/residual_nlf_state.cpp
    ${apx}/src/m2_event_engine.cpp
    ${apx}/src/streaming_engine.cpp
    ${apx}/src/query_orbit_plan.cpp
    shared/if3/src/result_processor.cpp
    ${upstream}/graph/graph.cpp
    ${upstream}/utility/graphoperations.cpp
)
target_compile_features(rapidflow-apx PRIVATE cxx_std_17)
target_include_directories(rapidflow-apx PRIVATE
    ${apx}/include
    shared/if3/include
    ${upstream}
    ${upstream}/graph
    ${upstream}/utility
    ${upstream}/configuration
)
target_link_libraries(rapidflow-apx PRIVATE OpenSSL::Crypto)

install(TARGETS rapidflow-apx RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR})
install(FILES README.md ALGORITHM.md PROVENANCE.md ${upstream}/LICENSE
        DESTINATION ${CMAKE_INSTALL_DOCDIR})
install(DIRECTORY examples DESTINATION ${CMAKE_INSTALL_DOCDIR})
