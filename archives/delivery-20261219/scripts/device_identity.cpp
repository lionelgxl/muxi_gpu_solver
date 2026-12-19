// Runtime identity observer. It launches no kernel and changes no solver data.
#include <cuda_runtime_api.h>
#include <cstdio>
#include <cstdlib>
#include <unistd.h>

__attribute__((constructor)) static void record_identity() {
    const char *path=std::getenv("DELIVERY_DEVICE_IDENTITY");
    if (!path) return;
    int device=-1,count=0;
    cudaDeviceProp p{};
    cudaError_t status=cudaGetDevice(&device);
    if (status==cudaSuccess) status=cudaGetDeviceCount(&count);
    if (status==cudaSuccess) status=cudaGetDeviceProperties(&p,device);
    FILE *f=std::fopen(path,"w"); if (!f) return;
    std::fprintf(f,"{\"pid\":%d,\"cuda_status\":%d,\"logical_device\":%d,\"visible_device_count\":%d,\"name\":\"%s\",\"uuid\":\"",getpid(),int(status),device,count,p.name);
    for (int i=0;i<16;i++) { if (i==4||i==6||i==8||i==10) std::fputc('-',f); std::fprintf(f,"%02x",static_cast<unsigned char>(p.uuid.bytes[i])); }
    std::fprintf(f,"\"}\n"); std::fclose(f);
}
