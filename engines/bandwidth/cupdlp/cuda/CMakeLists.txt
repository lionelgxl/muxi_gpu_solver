enable_language(CXX CUDA)

if(CUPDLP_METAX)
    set(_cupdlp_cuda_lib STATIC)
    set(_cupdlp_cuda_separable OFF)
else()
    set(_cupdlp_cuda_lib SHARED)
    set(_cupdlp_cuda_separable ON)
endif()
add_library(cudalin ${_cupdlp_cuda_lib}
       ${CUPDLP_INCLUDE_DIR}/cuda/cupdlp_cuda_kernels.cu
       ${CUPDLP_INCLUDE_DIR}/cuda/cupdlp_cuda_kernels.cuh
       ${CUPDLP_INCLUDE_DIR}/cuda/cupdlp_cudalinalg.cuh
       ${CUPDLP_INCLUDE_DIR}/cuda/cupdlp_cudalinalg.cu
)
set_target_properties(cudalin PROPERTIES CUDA_SEPARABLE_COMPILATION ${_cupdlp_cuda_separable})
if(CUPDLP_METAX AND DEFINED ENV{HPCC_PATH})
    target_include_directories(cudalin PUBLIC
        "$ENV{HPCC_PATH}/include"
        "$ENV{HPCC_PATH}/include/hcr"
        "$ENV{HPCC_PATH}/include/common"
        "$ENV{HPCC_PATH}/include/hcc"
        "$ENV{HPCC_PATH}/include/hcblas"
        "$ENV{HPCC_PATH}/include/hcsparse")
endif()
target_include_directories(cudalin PUBLIC "${CMAKE_CUDA_PATH}/include")
target_compile_definitions(cudalin
        PUBLIC
        # If the debug configuration pass the DEBUG define to the compiler
        $<$<CONFIG:Debug>:-DCUPDLP_DEBUG=1>
)

target_link_libraries(cudalin ${CUDA_LIBRARY} m)

# add a test
add_executable(testcudalin test_cuda_linalg.c)
add_executable(testcublas test_cublas.c)

set_target_properties(testcudalin PROPERTIES CUDA_SEPARABLE_COMPILATION ${_cupdlp_cuda_separable})
target_link_libraries(testcudalin PRIVATE cudalin ${CUDA_LIBRARY})

set_target_properties(testcublas PROPERTIES CUDA_SEPARABLE_COMPILATION ${_cupdlp_cuda_separable})
target_link_libraries(testcublas PRIVATE cudalin ${CUDA_LIBRARY})
if(CUPDLP_METAX)
    target_link_options(testcudalin PRIVATE -no-pie)
    target_link_options(testcublas PRIVATE -no-pie)
endif()

