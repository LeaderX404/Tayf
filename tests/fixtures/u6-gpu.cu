// CUDA semantic comparator for PTX U6 CTA divergence/shared memory/barrier.
// Compile/run under an explicitly configured GPGPU-Sim CUDA environment.
#include <cuda_runtime.h>
#include <cstdio>
__global__ void test(unsigned *out) {
    __shared__ unsigned scratch[8];
    unsigned i=threadIdx.x;
    unsigned value=i<4?i+10:i+100;
    scratch[i]=value;
    __syncthreads();
    out[i]=value+scratch[0];
}
int main(){
    unsigned *dev=nullptr,actual[8];
    if(cudaMalloc(&dev,sizeof(actual))!=cudaSuccess)return 2;
    test<<<1,8>>>(dev);
    if(cudaGetLastError()!=cudaSuccess||cudaDeviceSynchronize()!=cudaSuccess||
       cudaMemcpy(actual,dev,sizeof(actual),cudaMemcpyDeviceToHost)!=cudaSuccess)return 3;
    if(cudaFree(dev)!=cudaSuccess)return 4;
    std::printf("TAYF_GPU_VALUES");for(auto n:actual)std::printf(" %u",n);std::printf("\n");return 0;
}
