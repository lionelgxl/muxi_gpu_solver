# 沐曦编译入口

`nvcc` 是本仓库为沐曦编译补的包装脚本。HPCC 自带的是 `cucc`，安装位置是 `$HPCC_PATH/tools/cu-bridge/bin/cucc`。厂商软件不提供这个名为 `nvcc` 的脚本。

`setup_overlay.sh` 在指定目录生成 CMake 使用的 `CUDA_HOME`。生成结果包含包装脚本、指向本机 HPCC 库的符号链接，以及把 `libcudart` 映射到 HPCC 运行库的链接脚本。CMake 3.22 还要求生成目录里有 `nvvm/libdevice`。HPCC 3.8.2.6 不提供这个目录，脚本把它链到本机已有的 `nvvm`，实测机器是 `/usr/local/cuda/nvvm`。设备编译仍然交给 `cucc`。HPCC 的库文件和 CUDA 的 `libdevice` 都留在机器上，不放进仓库。

```bash
export HPCC_PATH=/opt/hpcc
tools/muxi/setup_overlay.sh "$PWD/.muxi-cuda"
export CUDA_HOME="$PWD/.muxi-cuda"
```

`.muxi-cuda/` 是本机生成目录，不进入版本库。
