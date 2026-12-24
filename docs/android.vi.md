# Cài trên điện thoại Android cũ

[English](android.md)

Bạn cần điện thoại 64-bit đã root bằng Magisk, app [Termux](https://f-droid.org/packages/com.termux/) và Wi-Fi. Cách root mỗi máy một khác, hãy tìm hướng dẫn cho đúng máy của bạn trên [XDA](https://xdaforums.com). **Root sẽ xoá sạch dữ liệu trong máy.**

Các script này viết lại từ một máy Tecno Spark 10 Pro (Android 13, RAM 8 GB) đang chạy tốt. Máy khác chưa được thử, nên [xin báo lại kết quả](../CONTRIBUTING.md).

## 1. Cài Ubuntu

Trong Termux:

```sh
pkg install git tsu curl tar
git clone https://github.com/tohoanghuytech/phonenvr.git phonenvr
tsu
sh phonenvr/android/1-install-ubuntu.sh
```

Ubuntu 24.04 được cài vào `/data/local/ubuntu`. Android vẫn dùng bình thường.

## 2. Cài PhoneNVR trong Ubuntu

```sh
sh /data/local/phonenvr/ubuntu.sh          # từ đây là đang ở trong Ubuntu
git clone https://github.com/tohoanghuytech/phonenvr.git phonenvr
bash phonenvr/install.sh
```

Ghi lại địa chỉ trang web và mã kích hoạt. Đặt múi giờ trong `/etc/phonenvr.env` (`TZ=Asia/Ho_Chi_Minh`) rồi chạy `pnvr restart`, vì lịch ghi tính theo giờ này. Sau đó gõ `exit`.

## 3. Tự chạy khi bật máy

```sh
sh /data/local/phonenvr/2-autostart.sh
```

Khởi động lại máy, đợi một phút rồi mở `http://<IP điện thoại>:8090`. Script này cũng giữ CPU không ngủ và bỏ giới hạn số tiến trình chạy nền của Android.

## Nên biết

- **Màn hình hỏng:** dùng [scrcpy](https://github.com/Genymobile/scrcpy) trên máy tính, cần đã bật gỡ lỗi USB. Máy nào xuất hình qua USB-C thì cắm được màn hình và chuột.
- **Nóng máy:** tháo ốp, đừng để trong hộp kín hay ngoài nắng. Phần nhận diện người tự nghỉ khi CPU tới 65 °C hoặc pin tới 42 °C.
- **Sạc pin:** đọc cảnh báo về pin trong [README](../README.vi.md#an-toàn).
- **Thẻ nhớ:** thẻ exFAT trong khe của máy có thể chứa bản ghi cũ. Nếu không thấy thẻ, đặt `PNVR_SD_DEV` trong `/etc/phonenvr.env`.
- **Giải mã bằng chip:** không bắt buộc; trên máy gốc nó giảm CPU cho việc nhận diện người còn khoảng một phần ba. Chạy workflow `ffmpeg-android` của repo trong GitHub Actions (hoặc `hw/ffmpeg-android.sh` trên máy Linux), chép file `ffmpeg` tạo ra vào `/data/local/phonenvr-hw/ffmpeg` phía Android và cấp quyền chạy. Lần `pnvr restart` sau sẽ tự dùng.

## Gỡ bỏ

Chạy `sh /data/local/phonenvr/2-autostart.sh remove` rồi khởi động lại máy. Sau khi khởi động lại, không còn gì được gắn vào `/data/local/ubuntu`, lúc đó mới xoá được thư mục này (**gồm cả mọi bản ghi**). Tuyệt đối không xoá khi PhoneNVR đang chạy, vì `/dev` của Android đang gắn bên trong.
