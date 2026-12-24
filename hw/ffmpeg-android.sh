#!/usr/bin/env bash
# Build ffmpeg cho Android arm64 với MediaCodec (chạy trên GitHub Actions: cần Android NDK cho máy x86_64).
# Chỉ bật đúng những gì worker.py cần: đọc nut/mp4 từ pipe/file, giải mã H.264/H.265 (phần cứng + phần mềm dự phòng),
# lọc scale/showinfo/format, xuất rawvideo ra pipe. Kết quả: out/ffmpeg (+ out/BUILDINFO).
set -euo pipefail
VER=${FFMPEG_VER:-8.0.1}
API=${ANDROID_API:-29}
NDK=${ANDROID_NDK_LATEST_HOME:-${ANDROID_NDK_HOME:?thiếu Android NDK}}
TC=$NDK/toolchains/llvm/prebuilt/linux-x86_64
ROOT=$PWD
mkdir -p build out
cd build
curl -fsSL "https://ffmpeg.org/releases/ffmpeg-$VER.tar.xz" | tar xJ
cd "ffmpeg-$VER"
# Vá: MediaCodec báo "đổi định dạng đầu ra" sau khi đã gửi hết dữ liệu (file ngắn: chip chưa kịp ra khung nào)
# -> mediacodec_receive_frame trả EAGAIN lúc đang xả -> fftools "Assertion pkt failed at ffmpeg_dec.c" (7.1 và 8.0.1).
# Bọc lại: đang xả mà EAGAIN thì gọi tiếp (mỗi lần chờ tối đa 1 s, tối đa 10 lần).
python3 - <<'EOF'
p = "libavcodec/mediacodecdec.c"
t = open(p).read()
sig = "static int mediacodec_receive_frame(AVCodecContext *avctx, AVFrame *frame)\n{"
nxt = "static void mediacodec_decode_flush(AVCodecContext *avctx)\n{"
assert t.count(sig) == 1 and t.count(nxt) == 1, "mediacodecdec.c đã đổi: xem lại bản vá"
t = t.replace(sig, sig.replace("mediacodec_receive_frame(", "mediacodec_receive_frame_inner("))
wrap = """static int mediacodec_receive_frame(AVCodecContext *avctx, AVFrame *frame)
{
    MediaCodecH264DecContext *s = avctx->priv_data;
    int ret, tries = 0;
    do {
        ret = mediacodec_receive_frame_inner(avctx, frame);
    } while (ret == AVERROR(EAGAIN) && s->ctx && s->ctx->draining && ++tries < 10);
    return ret;
}

"""
t = t.replace(nxt, wrap + nxt)
open(p, "w").write(t)
print("đã vá mediacodecdec.c")
EOF
./configure \
  --target-os=android --arch=aarch64 --cpu=armv8-a --enable-cross-compile \
  --cc="$TC/bin/aarch64-linux-android$API-clang" --cxx="$TC/bin/aarch64-linux-android$API-clang++" \
  --nm="$TC/bin/llvm-nm" --ar="$TC/bin/llvm-ar" --ranlib="$TC/bin/llvm-ranlib" --strip="$TC/bin/llvm-strip" \
  --sysroot="$TC/sysroot" --pkg-config=false \
  --disable-everything --disable-doc --disable-debug --disable-ffplay --disable-ffprobe --enable-ffmpeg \
  --disable-network --disable-autodetect --enable-pic \
  --enable-jni --enable-mediacodec \
  --enable-decoder=hevc_mediacodec,h264_mediacodec,hevc,h264 \
  --enable-parser=hevc,h264 \
  --enable-demuxer=nut,mov,hevc,h264,mpegts \
  --enable-muxer=rawvideo,null,nut \
  --enable-encoder=rawvideo,wrapped_avframe \
  --enable-filter=scale,showinfo,format,null,copy,select \
  --enable-bsf=noise,hevc_mp4toannexb,h264_mp4toannexb,null \
  --enable-protocol=pipe,file \
  --enable-swscale
make -j"$(nproc)"
"$TC/bin/llvm-strip" ffmpeg
cp ffmpeg "$ROOT/out/ffmpeg"
{
  echo "ffmpeg $VER, Android API $API, NDK $(basename "$NDK")"
  grep -E "^(CONFIG_(MEDIACODEC|JNI|HEVC_MEDIACODEC_DECODER|H264_MEDIACODEC_DECODER))=" ffbuild/config.mak || true
  "$TC/bin/llvm-readelf" -d ffmpeg | grep NEEDED
} > "$ROOT/out/BUILDINFO"
cat "$ROOT/out/BUILDINFO"
ls -l "$ROOT/out"
