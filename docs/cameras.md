# Camera compatibility

PhoneNVR needs an **RTSP** address. **ONVIF** adds discovery and pan/tilt.

| Brand | Used on the original system | Typical RTSP path | Notes |
|---|---|---|---|
| Tenda | Yes | `/profile0`, `/profile1` (sub) | |
| Hikvision | No | `:554/Streaming/Channels/101`, `102` (sub) | |
| EZVIZ, and models made by EZVIZ | Yes | `:554/ch1/main`, `/ch1/sub` | User `admin`, password is the code on the label. Many models have no ONVIF: pan/tilt needs the [Hikvision SDK](hikvision.md) |
| Imou, Dahua | No | `:554/cam/realmonitor?channel=1&subtype=0`, `subtype=1` (sub) | Password is usually the Safety Code on the label |
| Yoosee, V380 | Partly | `:554/onvif1`, `/onvif2` (sub) | RTSP is broken in some firmware versions. Often needs UDP transport |

"No" means the entry comes from general knowledge and has not been tried with PhoneNVR.

**Tested another camera? Add a row**, or open a "Camera report" issue. Include brand, model, firmware, RTSP path, codec, and whether ONVIF and pan/tilt work. Never post your password, public IP address or pictures of your home.

## Tips

- Choose **H.264** if you watch in many browsers. H.265 saves space, but needs hardware support in the browser.
- Set the key frame interval to about 2 seconds. Live view then opens faster.
- Use the sub stream for grids, and for recording if storage is short.
- Change passwords printed on the label, and keep cameras off the guest network.
