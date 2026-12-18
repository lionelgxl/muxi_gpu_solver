enable_language(CXX)
#############################################
# enable LP parsers
#############################################
if(CUPDLP_METAX)
    set(_cupdlp_wrap STATIC)
else()
    set(_cupdlp_wrap SHARED)
endif()
add_library(wrapper_lp ${_cupdlp_wrap}
        mps_lp.h mps_lp.c
)
target_link_libraries(
        wrapper_lp PUBLIC cupdlp
)
if (${CUDA_LIBRARY-NOTFOUND})
    message(NOTICE "- CPU version PDLP")
    target_compile_definitions(wrapper_lp
            PUBLIC
            -DCUPDLP_CPU=1
    )
endif()

#############################################
# enable HiGHS input targets
#############################################

message(NOTICE "--------------------- cuPDLP  HiGHS  CONFIG -----------------------")
include(../FindHiGHSConf.cmake)
add_library(wrapper_highs ${_cupdlp_wrap}
        mps_lp.h mps_lp.c
        wrapper_highs.cpp ${HiGHS_HEADER_FILES}
        wrapper_highs.h)

target_include_directories(
        wrapper_highs PUBLIC
        ${HiGHS_INCLUDE_DIR}
)
target_link_libraries(
        wrapper_highs PUBLIC cupdlp
        ${HiGHS_LIBRARY}
)
if (${CUDA_LIBRARY-NOTFOUND})
    message(NOTICE "- CPU version PDLP")
    target_compile_definitions(wrapper_highs
            PUBLIC
            -DCUPDLP_CPU=1
    )
endif()


#############################################
# cuPDLP-C binary using HiGHS as parsers
#############################################
add_executable(plc 
        ${HiGHS_HEADER_FILES}
        mps_highs.c
)
target_include_directories(
        plc PRIVATE
        ${HiGHS_INCLUDE_DIR}
        )
target_link_libraries(
        plc PUBLIC
        wrapper_highs
        ${HiGHS_LIBRARY}
)
set_target_properties(plc PROPERTIES OUTPUT_NAME "cluster-bandwidth")
if(CUPDLP_METAX)
    target_link_options(plc PRIVATE -no-pie)
endif()


if (${CUDA_LIBRARY-NOTFOUND})
    target_link_libraries(plc PRIVATE cupdlp m)
else ()
    target_link_libraries(plc PRIVATE cupdlp ${CUDA_LIBRARY} m)
endif ()
if (${CUDA_LIBRARY-NOTFOUND})
    add_custom_target(
            deploy
            COMMAND mv "${CMAKE_BINARY_DIR}/bin/cluster-bandwidth" "${CMAKE_BINARY_DIR}/bin/cluster-bandwidth-cpu"
            DEPENDS plc plc
    )
else()
    add_custom_target(
            deploy
            COMMAND mv "${CMAKE_BINARY_DIR}/bin/cluster-bandwidth" "${CMAKE_BINARY_DIR}/bin/cluster-bandwidth-gpu"
            DEPENDS plc plc
    )
endif ()