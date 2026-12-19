#!/bin/bash
# 在指定目录生成 CMake 使用的 CUDA_HOME。
# 目录里只有本仓库的包装脚本，以及指向本机 HPCC 的符号链接和链接脚本。
# 不复制 HPCC 的库文件。
set -euo pipefail
HPCC_PATH="${HPCC_PATH:-/opt/hpcc}"
PREFIX="${1:-}"
if [[ -z "$PREFIX" ]]; then
  echo "用法: HPCC_PATH=/opt/hpcc tools/muxi/setup_overlay.sh <输出目录>" >&2
  exit 1
fi
if [[ ! -x "$HPCC_PATH/tools/cu-bridge/bin/cucc" ]]; then
  echo "找不到 $HPCC_PATH/tools/cu-bridge/bin/cucc" >&2
  exit 1
fi
# CMake 3.22 用 nvvm/libdevice 判断 CUDA 库根目录。HPCC 3.8.2.6 不提供这个目录。
# 实测覆盖层把它链到本机 CUDA 工具包。设备编译仍然走 cucc。
nvvm=""
for candidate in "${CUDA_NVVM:-}" "$HPCC_PATH/nvvm" /usr/local/cuda/nvvm /usr/local/cuda-12.9/nvvm; do
  if [[ -n "$candidate" && -d "$candidate/libdevice" ]]; then
    nvvm="$candidate"
    break
  fi
done
if [[ -z "$nvvm" ]]; then
  echo "找不到 nvvm/libdevice。CMake 3.22 需要这个目录。可设置 CUDA_NVVM 指向含 libdevice 的 nvvm 目录。" >&2
  exit 1
fi
ROOT="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$PREFIX/bin" "$PREFIX/lib64" "$PREFIX/targets/x86_64-linux"
PREFIX="$(cd "$PREFIX" && pwd)"
nvvm="$(cd "$nvvm" && pwd)"
cp "$ROOT/nvcc" "$PREFIX/bin/nvcc"
chmod +x "$PREFIX/bin/nvcc"
ln -sfn "$HPCC_PATH/tools/cu-bridge/include" "$PREFIX/include"
ln -sfn "$HPCC_PATH/lib/libhcblas.so" "$PREFIX/lib64/libcublas.so"
ln -sfn "$HPCC_PATH/lib/libhcblasLt.so" "$PREFIX/lib64/libcublasLt.so"
ln -sfn "$HPCC_PATH/lib/libhcsparse.so" "$PREFIX/lib64/libcusparse.so"
ln -sfn "$HPCC_PATH/lib/libhcrand.so" "$PREFIX/lib64/libcurand.so"
ln -sfn "$HPCC_PATH/lib/libhccl.so" "$PREFIX/lib64/libnccl.so"
ln -sfn "$HPCC_PATH/lib/libsymbol_cu.so" "$PREFIX/lib64/libcuda.so"
ln -sfn "$HPCC_PATH/lib/libsymbol_cu.so" "$PREFIX/lib64/libcuda.so.1"
group="GROUP ( $HPCC_PATH/lib/libsymbol_cu.so $HPCC_PATH/lib/libruntime_cu.so $HPCC_PATH/lib/libhccompiler.so $HPCC_PATH/lib/libhcruntime.so )"
for name in libcudart.so libcudadevrt.so; do
  printf 'OUTPUT_FORMAT(elf64-x86-64)\n%s\n' "$group" > "$PREFIX/lib64/$name"
done
ln -sfn libcudart.so "$PREFIX/lib64/libcudart.so.11.0"
ln -sfn libcudart.so "$PREFIX/lib64/libcudart_static.a"
ln -sfn libcudadevrt.so "$PREFIX/lib64/libcudadevrt.a"
ln -sfn "$nvvm" "$PREFIX/nvvm"
ln -sfn "$PREFIX/include" "$PREFIX/targets/x86_64-linux/include"
ln -sfn "$PREFIX/lib64" "$PREFIX/targets/x86_64-linux/lib"
printf '11.6\n' > "$PREFIX/version.txt"
echo "$PREFIX"
