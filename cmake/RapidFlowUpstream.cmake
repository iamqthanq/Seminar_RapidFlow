set(RAPIDFLOW_UPSTREAM_DIR "${PROJECT_SOURCE_DIR}/deps/rapidflow" CACHE PATH
    "Directory containing the verified RapidFlow upstream subset")

file(STRINGS "${CMAKE_CURRENT_LIST_DIR}/rapidflow-upstream.sha256" rapidflow_files)
foreach(entry IN LISTS rapidflow_files)
    if(NOT entry MATCHES "^([0-9a-f]+)  (.+)$")
        message(FATAL_ERROR "Malformed RapidFlow dependency checksum: ${entry}")
    endif()
    set(expected "${CMAKE_MATCH_1}")
    set(relative_path "${CMAKE_MATCH_2}")
    set(dependency "${RAPIDFLOW_UPSTREAM_DIR}/${relative_path}")
    if(NOT EXISTS "${dependency}")
        message(FATAL_ERROR
            "Missing RapidFlow dependency ${relative_path}. Run bash scripts/setup-upstream.sh "
            "or use -DRAPIDFLOW_UPSTREAM_DIR with a verified offline copy.")
    endif()
    file(SHA256 "${dependency}" observed)
    if(NOT observed STREQUAL expected)
        message(FATAL_ERROR "SHA-256 mismatch for RapidFlow dependency ${relative_path}.")
    endif()
endforeach()
