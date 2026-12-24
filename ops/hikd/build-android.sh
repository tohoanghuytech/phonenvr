#!/bin/bash
# Biên dịch chéo hikd cho Android arm64 (chạy native phía Android của PhoneNVR), sinh hikd-android
# và libhikcrypto-android.so (chép lên máy đặt tên libhikcrypto.so, cạnh hikd; xem hikcrypto.c).
#   NDK=<thư mục Android NDK>  SDK_LIB=<thư mục .so HCNetSDK Android arm64>  SDK_INC=<thư mục chứa HCNetSDK.h>
set -e
NDK=${NDK:-$HOME/android-ndk-r27c}
SDK_LIB=${SDK_LIB:-$HOME/hcnetsdk/android/arm64-v8a}
SDK_INC=${SDK_INC:-$HOME/hcnetsdk/android/include}
CXX=${CXX:-$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android33-clang++}
CC=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android33-clang
[ -x "$CXX" ] || { echo "không thấy trình biên dịch $CXX (đặt NDK=...)" >&2; exit 1; }
[ -f "$SDK_LIB/libhcnetsdk.so" ] || { echo "không thấy $SDK_LIB/libhcnetsdk.so (đặt SDK_LIB=...)" >&2; exit 1; }
[ -f "$SDK_LIB/libcrypto.so" ] || { echo "không thấy $SDK_LIB/libcrypto.so (đặt SDK_LIB=...)" >&2; exit 1; }
[ -f "$SDK_INC/HCNetSDK.h" ] || { echo "không thấy $SDK_INC/HCNetSDK.h (đặt SDK_INC=...)" >&2; exit 1; }
SDK_LIB=$(realpath "$SDK_LIB"); SDK_INC=$(realpath "$SDK_INC")
cd "$(dirname "$0")"
rm -f hikd-android libhikcrypto-android.so
# -static-libstdc++: khỏi phải chép thêm libc++_shared.so lên máy
"$CXX" -O1 -w -std=c++11 -static-libstdc++ -I"$SDK_INC" hikd.cpp -o hikd-android -L"$SDK_LIB" -lhcnetsdk \
    -Wl,-rpath-link,"$SDK_LIB" -Wl,--allow-shlib-undefined
"$CC" -O2 -fPIC -shared hikcrypto.c -o libhikcrypto-android.so -L"$SDK_LIB" -lcrypto \
    -Wl,-soname,libhikcrypto.so -Wl,-rpath,'$ORIGIN'
md5sum hikd-android libhikcrypto-android.so
