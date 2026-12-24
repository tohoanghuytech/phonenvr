#!/bin/bash
# Biên dịch chéo hikd (x86_64) trên server Ubuntu. SDK=<thư mục HCNetSDK Linux64> (mặc định bên dưới).
set -e
SDK=${SDK:-$HOME/hcnetsdk/x64/EN-HCNetSDKV6.1.11.40_build20260922_linux64}
CXX=${CXX:-x86_64-linux-gnu-g++}
cd "$(dirname "$0")"
rm -f hikd libhikcrypto.so
[ -f "$SDK/incEn/HCNetSDK.h" ] || { echo "không thấy $SDK/incEn/HCNetSDK.h (đặt SDK=...)" >&2; exit 1; }
"$CXX" -O1 -w -std=c++11 -I"$SDK/incEn" hikd.cpp -o hikd -L"$SDK/lib" -lhcnetsdk -lpthread \
    -Wl,-rpath-link,"$SDK/lib" -Wl,-rpath-link,"$SDK/lib/HCNetSDKCom" 2>&1 | grep -v -i "libuuid" || true
[ -x hikd ] || { echo "build lỗi" >&2; exit 1; }
# lớp giữ khoá RSA (xem hikcrypto.c); đặt cạnh hikd
"${CC:-x86_64-linux-gnu-gcc}" -O2 -w -shared -fPIC hikcrypto.c -o libhikcrypto.so -L"$SDK/lib" -l:libcrypto.so.3 -ldl -lpthread
md5sum hikd libhikcrypto.so
