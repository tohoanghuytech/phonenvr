<img src="docs/img/logo.svg" width="96" alt="PhoneNVR logo">

# PhoneNVR

**Biến điện thoại Android cũ, kể cả máy hỏng màn hình, thành đầu ghi cho mọi camera trong nhà.**

[English](README.md)

Điện thoại cũ là một máy tính nhỏ, êm, ít tốn điện, có sẵn pin, Wi-Fi và bộ nhớ. PhoneNVR dùng nó làm đầu ghi (NVR): xem, ghi và tìm lại hình của nhiều hãng camera trên cùng một trang web, ngay trong mạng nhà bạn, không cần thuê bao. Phần mềm này cũng chạy được trên Raspberry Pi hoặc máy tính.

| Xem lại và sự kiện | Tình trạng máy |
|---|---|
| ![Trang xem lại có dòng thời gian và sự kiện có người](docs/img/playback.png) | ![Trang hệ thống: bộ nhớ, nhiệt độ, pin](docs/img/system.png) |

<sub>Ảnh minh hoạ dùng hình thử do máy tạo, không phải camera thật.</sub>

> **Dự án mới ở giai đoạn đầu.** Nó tách ra từ một hệ thống đang theo dõi chín camera hằng ngày bằng một chiếc điện thoại. Bộ cài trong repo này đã thử trên máy tính Ubuntu 24.04 mới cài. Các script Android được viết lại từ cách cài trên chiếc điện thoại đó, nhưng chưa chạy thử trên máy khác. [Rất mong bạn thử và góp ý.](CONTRIBUTING.md)

## Làm được gì

- **Nhiều camera, nhiều hãng.** Camera nào có RTSP đều dùng được; camera có ONVIF thì tự dò được trong mạng. Xem [danh sách tương thích](docs/cameras.md).
- **Xem trực tiếp** trên trình duyệt: chia lưới, chia nhóm camera, đổi SD/HD, xem hình trong hình nếu trình duyệt hỗ trợ.
- **Ghi theo lịch** riêng từng camera, không nén lại nên một điện thoại ghi được nhiều camera.
- **Xem lại** trên dòng thời gian có đánh dấu lúc có người, tải được đoạn video.
- **Nhận diện người ngay trên máy**, không gửi ảnh lên dịch vụ đám mây nào. Vẽ được vùng nhận diện và loại các lần báo nhầm.
- **Quay camera và lưu vị trí** qua ONVIF, hoặc qua SDK của Hikvision nếu bạn tự cung cấp SDK.
- **Tự lo bộ nhớ.** Bản ghi cũ được xoá trước khi đầy máy. Có thể chuyển bản ghi sang thẻ nhớ hoặc Google Drive của bạn.
- **Báo qua Telegram** khi có người, camera mất kết nối, dừng ghi hoặc sắp hết bộ nhớ. Mặc định đều tắt.
- **Tài khoản người xem** chỉ thấy các nhóm camera bạn cho phép.
- **App Android TV**, chỉ xem trực tiếp. Mã nguồn ở `android-tv/`.
- **Hợp với điện thoại.** Các việc chạy nền tự nghỉ khi CPU hoặc pin nóng.

## Cần chuẩn bị

| | Điện thoại Android đã root | Raspberry Pi hoặc máy tính |
|---|---|---|
| Bộ xử lý | ARM 64-bit (`aarch64`) | arm64 hoặc amd64 |
| Hệ điều hành | Android đã root bằng Magisk | Ubuntu 24.04 hoặc Debian 13 trở lên |
| Bộ nhớ trống | Nên có từ 30 GB | như bên trái |
| Mạng | Cùng mạng với camera | như bên trái |

Mặc định PhoneNVR luôn chừa ít nhất 10 GB trống. Máy ít bộ nhớ thì giảm mức này trong phần [cài đặt](#cài-đặt-máy).

**Trên Android bắt buộc phải root.** Root sẽ xoá sạch dữ liệu và có thể mất bảo hành, nên hãy dùng máy bạn không cần nữa. Nếu màn hình hỏng, bạn vẫn điều khiển được máy từ máy tính qua cáp USB bằng [scrcpy](https://github.com/Genymobile/scrcpy), miễn là đã bật gỡ lỗi USB từ trước.

## Cài đặt

### Trên điện thoại Android cũ

Làm theo [hướng dẫn cho Android](docs/android.vi.md). Tóm tắt: cài Ubuntu chạy song song với Android, cài PhoneNVR trong Ubuntu, rồi bật tự khởi động.

### Trên Raspberry Pi hoặc máy tính

```bash
git clone https://github.com/tohoanghuytech/phonenvr.git phonenvr
cd phonenvr
sudo bash install.sh
```

Máy yếu thì dùng `sudo bash install.sh --no-ai` để bỏ phần nhận diện người.

Cài xong, màn hình hiện địa chỉ trang web và mã kích hoạt. Muốn nâng cấp thì chạy `git pull` rồi chạy lại bộ cài. Camera, cài đặt và bản ghi được giữ nguyên.

## Dùng lần đầu

1. Mở `http://<IP của máy>:8090`, nhập mã kích hoạt và đặt mật khẩu quản trị.
2. Vào **Cài đặt**, bấm **Thêm camera**. Chọn camera tìm thấy trong mạng, hoặc tự điền địa chỉ, tài khoản và mật khẩu của camera.
3. Bấm **Thử kết nối**, rồi lưu.
4. Xem ở các mục **Trực tiếp**, **Xem lại** và **Sự kiện**. Máy quét người sau khi ghi xong mỗi đoạn 15 phút, nên sự kiện và thông báo sẽ trễ chừng đó.

Nên đặt IP cố định cho máy trong router để địa chỉ trang web không đổi. Trên điện thoại, bạn có thể thêm trang vào màn hình chính và dùng như một app.

## Cài đặt máy

Hầu hết cài đặt nằm trên trang web. Những gì thuộc về máy nằm trong `/etc/phonenvr.env`: mạng được phép truy cập, dung lượng chừa trống, múi giờ, thẻ nhớ. Sửa xong thì chạy `sudo pnvr restart`.

```text
sudo pnvr                 xem trạng thái
sudo pnvr restart         khởi động lại
sudo pnvr logs            xem nhật ký
sudo pnvr code            quên mật khẩu: lấy mã kích hoạt mới
```

## Xem từ ngoài nhà

**Đừng mở cổng (port forward) của PhoneNVR trên router.** Trang web dùng HTTP không mã hoá, chỉ dành cho mạng riêng. Hãy dùng VPN như [Tailscale](https://tailscale.com) hoặc WireGuard. Địa chỉ Tailscale được cho phép sẵn.

## An toàn

- **Pin.** Điện thoại cắm sạc liên tục có thể phồng pin, quá nóng hoặc cháy. Không dùng máy đã phồng pin. Nên giới hạn sạc khoảng 60% nếu máy hoặc công cụ như [ACC](https://github.com/VR-25/acc) hỗ trợ, đặt nơi thoáng, xa đồ dễ cháy và kiểm tra thường xuyên.
- **Quyền riêng tư.** Chỉ ghi hình nơi bạn được phép, báo cho người liên quan biết và tuân thủ pháp luật.
- **Không phải hệ thống báo động đạt chuẩn.** Đừng chỉ dựa vào nó ở nơi liên quan tới an toàn tính mạng.

## Cách hoạt động

```text
camera ──RTSP──> MediaMTX ──> file MP4 15 phút ──> worker.py: tìm người
                    │                                  │
                    └── WebRTC / HLS ──> cctv.py: trang web, lịch ghi, bộ nhớ, thông báo ──> trình duyệt, TV
```

Chi tiết (tiếng Anh): [docs/architecture.md](docs/architecture.md).

## Đóng góp

Hiện dự án cần nhất: kết quả thử trên các dòng điện thoại khác, danh sách camera tương thích, [bản dịch giao diện](docs/translating.md), và cách cài không cần root. Bắt đầu từ [CONTRIBUTING.md](CONTRIBUTING.md), viết bằng tiếng Việt hay tiếng Anh đều được. Lỗi bảo mật xin [báo riêng](SECURITY.md).

## Giấy phép

[MIT](LICENSE). Các phần của bên thứ ba ghi trong [THIRD_PARTY.md](THIRD_PARTY.md).
