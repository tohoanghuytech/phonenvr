"""Bộ phát hiện người (NanoDet-Plus) + tìm và nhận diện khuôn mặt (YuNet + SFace).
Mô hình từ OpenCV Zoo (Apache-2.0). Phần xử lý đầu ra NanoDet viết lại theo
kích thước tensor để chạy đúng trên OpenCV 5."""
import os

import cv2
import numpy as np

M = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "")


class PersonDetector:
    SIZE = 416
    REG_MAX = 7

    def __init__(self, thresh=0.45):
        self.thresh = thresh
        self.net = cv2.dnn.readNet(M + "object_detection_nanodet_2022nov.onnx")
        self.mean = np.array([103.53, 116.28, 123.675], np.float32)
        self.std = np.array([57.375, 57.12, 58.395], np.float32)
        self.proj = np.arange(self.REG_MAX + 1, dtype=np.float32)

    def _letterbox(self, img):
        h, w = img.shape[:2]
        s = self.SIZE / max(h, w)
        nh, nw = int(round(h * s)), int(round(w * s))
        top, left = (self.SIZE - nh) // 2, (self.SIZE - nw) // 2
        out = np.zeros((self.SIZE, self.SIZE, 3), np.uint8)
        out[top:top + nh, left:left + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
        return out, s, top, left

    def detect(self, img):
        """Trả về list (x1, y1, x2, y2, điểm) của người, theo toạ độ ảnh gốc."""
        lb, s, top, left = self._letterbox(img)
        blob = cv2.dnn.blobFromImage((lb.astype(np.float32) - self.mean) / self.std)
        self.net.setInput(blob)
        outs = [o.reshape(o.shape[-2], o.shape[-1]) for o in self.net.forward(self.net.getUnconnectedOutLayersNames())]
        cls = {o.shape[0]: o for o in outs if o.shape[1] == 80}
        reg = {o.shape[0]: o for o in outs if o.shape[1] == 4 * (self.REG_MAX + 1)}
        boxes, scores = [], []
        for n, c in cls.items():
            if n not in reg:
                continue
            side = int(round(np.sqrt(n)))
            stride = self.SIZE / side
            score = c[:, 0]  # lớp 0 = person
            keep = np.where(score >= self.thresh)[0]
            if keep.size == 0:
                continue
            r = reg[n][keep].reshape(-1, 4, self.REG_MAX + 1)
            r = np.exp(r - r.max(axis=2, keepdims=True))
            dist = (r / r.sum(axis=2, keepdims=True)) @ self.proj * stride
            cy, cx = np.divmod(keep, side)
            cx = cx * stride + 0.5 * (stride - 1)
            cy = cy * stride + 0.5 * (stride - 1)
            b = np.stack([cx - dist[:, 0], cy - dist[:, 1], cx + dist[:, 2], cy + dist[:, 3]], axis=1)
            boxes.append(b)
            scores.append(score[keep])
        if not boxes:
            return []
        boxes = np.concatenate(boxes)
        scores = np.concatenate(scores)
        wh = boxes.copy()
        wh[:, 2:] -= wh[:, :2]
        idx = cv2.dnn.NMSBoxes(wh.tolist(), scores.tolist(), self.thresh, 0.6)
        h, w = img.shape[:2]
        res = []
        for i in np.array(idx).flatten():
            x1, y1, x2, y2 = boxes[i]
            x1 = max(0, (x1 - left) / s); x2 = min(w, (x2 - left) / s)
            y1 = max(0, (y1 - top) / s); y2 = min(h, (y2 - top) / s)
            res.append((int(x1), int(y1), int(x2), int(y2), float(scores[i])))
        return res


class FaceEngine:
    MATCH = 0.363  # ngưỡng cosine khuyến nghị của SFace

    def __init__(self, min_score=0.8):
        self.det = cv2.FaceDetectorYN.create(M + "face_detection_yunet_2023mar.onnx", "", (320, 320), min_score)
        self.rec = cv2.FaceRecognizerSF.create(M + "face_recognition_sface_2021dec.onnx", "")

    def faces(self, img, min_size=40):
        """Trả về list (khung mặt, vector đặc trưng) cho các mặt đủ lớn và rõ."""
        h, w = img.shape[:2]
        self.det.setInputSize((w, h))
        _, found = self.det.detect(img)
        res = []
        if found is None:
            return res
        for f in found:
            if f[2] < min_size or f[3] < min_size:
                continue
            feat = self.rec.feature(self.rec.alignCrop(img, f))
            res.append((f, feat / np.linalg.norm(feat)))
        return res

    @staticmethod
    def best_match(feat, known):
        """known: dict tên -> mảng vector (đã chuẩn hoá). Trả về (tên, điểm)."""
        best, score = None, -1.0
        for name, vecs in known.items():
            s = float(np.max(vecs @ feat.ravel()))
            if s > score:
                best, score = name, s
        return best, score
