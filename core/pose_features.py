"""从姿态关键点提取几何特征。

只计算位置、中点和角度，不判断坐姿是否异常。

角度使用图像坐标系，单位为度：
- 原点在图像左上角，x 向右增大，y 向下增大。
- 0° 指向图像右方，正角度为顺时针，范围是 (-180, 180]。
- 肩部连线没有方向，会再折叠到 (-90, 90]。0° 表示肩线水平；
  正值表示画面右侧的肩膀更低，负值表示画面右侧的肩膀更高。
- 躯干方向从肩部中点指向髋部中点。90° 表示竖直向下。
"""

import math
from dataclasses import dataclass

from config.settings import MIN_LANDMARK_CONFIDENCE

# MediaPipe Pose Landmarker 的 33 点模型索引。
LANDMARK_INDEX = {
    "nose": 0,
    "left_ear": 7,
    "right_ear": 8,
    "left_shoulder": 11,
    "right_shoulder": 12,
    "left_hip": 23,
    "right_hip": 24,
}


@dataclass(frozen=True)
class LandmarkPoint:
    """一个原始关键点。无效时坐标为空，并写明原因。"""

    name: str
    x: float | None
    y: float | None
    pixel_x: int | None
    pixel_y: int | None
    visibility: float | None
    presence: float | None
    valid: bool
    invalid_reason: str


@dataclass(frozen=True)
class SegmentMidpoint:
    """两个关键点的中点。"""

    name: str
    x: float | None
    y: float | None
    pixel_x: int | None
    pixel_y: int | None
    valid: bool
    invalid_reason: str


@dataclass(frozen=True)
class AngleResult:
    """一个角度特征。无效时 degrees 为 None，不会写入 NaN。"""

    name: str
    degrees: float | None
    valid: bool
    invalid_reason: str


@dataclass(frozen=True)
class PoseFeatures:
    """一帧几何特征。"""

    landmarks: dict[str, LandmarkPoint]
    shoulder_midpoint: SegmentMidpoint
    hip_midpoint: SegmentMidpoint
    shoulder_angle: AngleResult
    torso_angle: AngleResult


class PoseFeatureExtractor:
    """把 Pose Landmarker 的关键点列表转成可计算的几何特征。"""

    def __init__(self, min_confidence: float = MIN_LANDMARK_CONFIDENCE):
        if not 0.0 <= min_confidence <= 1.0:
            raise ValueError("最低可信度阈值必须在 0 到 1 之间。")
        self.min_confidence = min_confidence

    def evaluate_landmark(self, landmark) -> tuple[bool, str]:
        """判断单个关键点能否参与几何计算。

        visibility 或 presence 缺失时不因此判无效；字段存在但低于阈值时无效。
        """
        if landmark is None:
            return False, "关键点缺失"
        x = getattr(landmark, "x", None)
        y = getattr(landmark, "y", None)
        if x is None or y is None:
            return False, "坐标缺失"
        visibility = getattr(landmark, "visibility", None)
        if visibility is not None and visibility < self.min_confidence:
            return False, "visibility 不足"
        presence = getattr(landmark, "presence", None)
        if presence is not None and presence < self.min_confidence:
            return False, "presence 不足"
        return True, ""

    def extract(
        self,
        landmarks,
        image_width: int,
        image_height: int,
    ) -> PoseFeatures:
        """提取关键点、中点和角度。关键点不足时返回无效结果。"""
        points = {
            name: self._read_point(landmarks, index, name, image_width, image_height)
            for name, index in LANDMARK_INDEX.items()
        }
        shoulder_midpoint = self._midpoint(
            "shoulder",
            points["left_shoulder"],
            points["right_shoulder"],
            image_width,
            image_height,
        )
        hip_midpoint = self._midpoint(
            "hip",
            points["left_hip"],
            points["right_hip"],
            image_width,
            image_height,
        )
        shoulder_angle = self._shoulder_angle(
            points["left_shoulder"],
            points["right_shoulder"],
        )
        torso_angle = self._directed_angle(
            "torso",
            shoulder_midpoint,
            hip_midpoint,
        )
        return PoseFeatures(
            landmarks=points,
            shoulder_midpoint=shoulder_midpoint,
            hip_midpoint=hip_midpoint,
            shoulder_angle=shoulder_angle,
            torso_angle=torso_angle,
        )

    def _read_point(
        self,
        landmarks,
        index: int,
        name: str,
        image_width: int,
        image_height: int,
    ) -> LandmarkPoint:
        landmark = self._landmark_at(landmarks, index)
        visibility = getattr(landmark, "visibility", None) if landmark is not None else None
        presence = getattr(landmark, "presence", None) if landmark is not None else None
        valid, reason = self.evaluate_landmark(landmark)
        if image_width <= 0 or image_height <= 0:
            return LandmarkPoint(
                name=name,
                x=getattr(landmark, "x", None) if landmark is not None else None,
                y=getattr(landmark, "y", None) if landmark is not None else None,
                pixel_x=None,
                pixel_y=None,
                visibility=visibility,
                presence=presence,
                valid=False,
                invalid_reason="图像尺寸无效",
            )
        if not valid:
            return LandmarkPoint(
                name=name,
                x=None,
                y=None,
                pixel_x=None,
                pixel_y=None,
                visibility=visibility,
                presence=presence,
                valid=False,
                invalid_reason=reason,
            )

        x = float(landmark.x)
        y = float(landmark.y)
        return LandmarkPoint(
            name=name,
            x=x,
            y=y,
            pixel_x=self._to_pixel(x, image_width),
            pixel_y=self._to_pixel(y, image_height),
            visibility=visibility,
            presence=presence,
            valid=True,
            invalid_reason="",
        )

    def _midpoint(
        self,
        name: str,
        start: LandmarkPoint,
        end: LandmarkPoint,
        image_width: int,
        image_height: int,
    ) -> SegmentMidpoint:
        if not start.valid or not end.valid:
            reason = self._join_reasons(start, end)
            return SegmentMidpoint(name, None, None, None, None, False, reason)
        if image_width <= 0 or image_height <= 0:
            return SegmentMidpoint(name, None, None, None, None, False, "图像尺寸无效")

        x = (start.x + end.x) / 2
        y = (start.y + end.y) / 2
        return SegmentMidpoint(
            name=name,
            x=x,
            y=y,
            pixel_x=self._to_pixel(x, image_width),
            pixel_y=self._to_pixel(y, image_height),
            valid=True,
            invalid_reason="",
        )

    def _shoulder_angle(self, left: LandmarkPoint, right: LandmarkPoint) -> AngleResult:
        """肩线相对水平轴的有符号倾角，折叠到 (-90, 90]。"""
        angle = self._directed_angle("shoulder", left, right)
        if not angle.valid or angle.degrees is None:
            return angle
        folded = angle.degrees
        if folded > 90:
            folded -= 180
        elif folded <= -90:
            folded += 180
        return AngleResult("shoulder", folded, True, "")

    def _directed_angle(self, name: str, start, end) -> AngleResult:
        """从 start 指向 end 的角度。重合时返回无效，不计算 atan2。"""
        if not start.valid or not end.valid:
            return AngleResult(name, None, False, self._join_reasons(start, end))
        dx = end.pixel_x - start.pixel_x
        dy = end.pixel_y - start.pixel_y
        if dx == 0 and dy == 0:
            return AngleResult(name, None, False, "两点重合")
        degrees = math.degrees(math.atan2(dy, dx))
        if not math.isfinite(degrees):
            return AngleResult(name, None, False, "角度无效")
        return AngleResult(name, degrees, True, "")

    @staticmethod
    def _landmark_at(landmarks, index: int):
        if landmarks is None:
            return None
        try:
            if index < 0 or index >= len(landmarks):
                return None
        except TypeError:
            return None
        return landmarks[index]

    @staticmethod
    def _to_pixel(normalized: float, size: int) -> int:
        pixel = int(normalized * size)
        if pixel < 0:
            return 0
        if pixel > size - 1:
            return size - 1
        return pixel

    @staticmethod
    def _join_reasons(start, end) -> str:
        reasons = []
        for point in (start, end):
            if point.valid or not point.invalid_reason:
                continue
            reason = f"{point.name}: {point.invalid_reason}"
            if reason not in reasons:
                reasons.append(reason)
        return "；".join(reasons) if reasons else "关键点无效"
