

set(CUPDLP_INCLUDE_DIR "${PROJECT_SOURCE_DIR}/cupdlp/")
file(GLOB CUPDLP_INCLUDE_HEADERS
        "${CUPDLP_INCLUDE_DIR}/*.h"
)
file(GLOB CUPDLP_SOURCE_FILES
        "${CUPDLP_INCLUDE_DIR}/*.c"
)

if(CUPDLP_METAX)
    set(_cupdlp_lib_kind STATIC)
else()
    set(_cupdlp_lib_kind SHARED)
endif()
add_library(cupdlp ${_cupdlp_lib_kind}
        ${CUPDLP_INCLUDE_HEADERS}
        ${CUPDLP_SOURCE_FILES}
)
target_compile_definitions(cupdlp
        PUBLIC
        # If the debug configuration pass the DEBUG define to the compiler
        $<$<CONFIG:Debug>:-DCUPDLP_DEBUG=1>
)

if (${CUDA_LIBRARY-NOTFOUND})
    message(NOTICE "- CPU version PDLP")
    target_compile_definitions(cupdlp
            PUBLIC
            -DCUPDLP_CPU=1
    )
    target_link_libraries(cupdlp m)
else()
    add_subdirectory(cuda)
    message(NOTICE "- GPU version PDLP")
    target_include_directories(cupdlp PUBLIC "${CMAKE_CUDA_PATH}/include")
    target_link_libraries(cupdlp PRIVATE cudalin ${CUDA_LIBRARY} m)
    set_target_properties(cupdlp PROPERTIES CUDA_SEPARABLE_COMPILATION OFF)
    if(CUPDLP_METAX AND DEFINED ENV{HPCC_PATH})
        target_include_directories(cupdlp PUBLIC
            "$ENV{HPCC_PATH}/include"
            "$ENV{HPCC_PATH}/include/hcr"
            "$ENV{HPCC_PATH}/include/common"
            "$ENV{HPCC_PATH}/include/hcc"
            "$ENV{HPCC_PATH}/include/hcblas"
            "$ENV{HPCC_PATH}/include/hcsparse")
    endif()
endif ()
