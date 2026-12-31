"""单帧头部和躯干判断。

侧面规则适用于侧向摄像头。正面、背面和俯视使用各自的几何指标。
预览画面不做水平镜像，图像右侧就是摄像头画面的右侧。
MediaPipe 的左右是人体解剖左右，不直接当作画面左右。

侧面的前倾方向由人脸朝向决定，不把任意水平偏移都当成前倾：
- 朝画面右侧时，前倾是图像 x 增大的方向。
- 朝画面左侧时，前倾是图像 x 减小的方向。
- 朝向配置为 auto 时，用鼻子相对所选耳朵的位置估计。
  两者距离过近，说明接近正面，返回“方向无法可靠判断”。

这些指标不是医学诊断。本模块只看当前帧，不累计持续时间。
"""

import math
from dataclasses import dataclass

from config.settings import (
    HEAD_FORWARD_ANGLE_THRESHOLD,
    MIN_FACING_SEPARATION_RATIO,
    POSTURE_FACING_MODE,
    TORSO_FORWARD_DEGREES_THRESHOLD,
)
from core.pose_features import LandmarkPoint, PoseFeatures

STATE_NORMAL = "正常范围"
STATE_SUSPECTED = "疑似前倾"
STATE_UNKNOWN = "无法判断"

_FACING_RIGHT = "image_right"
_FACING_LEFT = "image_left"
_FACING_AUTO = "auto"
_SIDE_PAIRS = (
    ("left", "left_ear", "left_shoulder"),
    ("right", "right_ear", "right_shoulder"),
)


@dataclass(frozen=True)
class UsedLandmark:
    """判断时用到的关键点及其可信度。"""

    name: str
    visibility: float | None
    presence: float | None
    valid: bool


@dataclass(frozen=True)
class PostureIndicator:
    """一项单帧判断。头部和躯干各用一个，互不覆盖。"""

    name: str
    value: float | None
    unit: str
    state: str
    valid: bool
    invalid_reason: str
    landmarks: tuple[UsedLandmark, ...]
    enter_threshold: float | None = None
    recover_threshold: float | None = None
    lower_is_worse: bool = False


@dataclass(frozen=True)
class PostureAssessment:
    """当前帧的头部和躯干判断。"""

    head: PostureIndicator
    torso: PostureIndicator
    facing_sign: int | None
    facing_reason: str
    view: str = "side"


class PostureAnalyzer:
    """根据几何特征做单帧前倾分类。"""

    def __init__(
        self,
        facing_mode: str = POSTURE_FACING_MODE,
        head_forward_angle_threshold: float = HEAD_FORWARD_ANGLE_THRESHOLD,
        torso_forward_degrees_threshold: float = TORSO_FORWARD_DEGREES_THRESHOLD,
        min_facing_separation_ratio: float = MIN_FACING_SEPARATION_RATIO,
        view: str = "side",
    ):
        self.facing_mode = facing_mode
        self.head_forward_angle_threshold = head_forward_angle_threshold
        self.torso_forward_degrees_threshold = torso_forward_degrees_threshold
        self.min_facing_separation_ratio = min_facing_separation_ratio
        self.view = view

    def analyze(self, features: PoseFeatures) -> PostureAssessment:
        """分别判断头部和躯干。一项无效不会改写另一项。"""
        view = self._resolve_view(features)
        if view == "front":
            return self._analyze_front(features)
        if view == "back":
            return self._analyze_back(features)
        if view == "top":
            return self._analyze_top(features)
        pair = self._select_pair(features)
        torso_length = self._torso_length(features)
        facing_sign, facing_reason = self._resolve_facing(features, pair, torso_length)
        head = self._assess_head(features, pair, torso_length, facing_sign)
        torso = self._assess_torso(features, facing_sign)
        return PostureAssessment(head, torso, facing_sign, facing_reason, "side")

    def _resolve_view(self, features: PoseFeatures) -> str:
        if self.view in ("side", "front", "back", "top"):
            return self.view
        nose = self._point(features, "nose")
        left_shoulder = self._point(features, "left_shoulder")
        right_shoulder = self._point(features, "right_shoulder")
        if not (left_shoulder.valid and right_shoulder.valid):
            return "side"
        if None in (left_shoulder.pixel_x, right_shoulder.pixel_x):
            return "side"
        span = abs(left_shoulder.pixel_x - right_shoulder.pixel_x)
        torso_length = self._torso_length(features)
        wide = span >= 40 and (torso_length is None or span >= torso_length * 0.35)
        if not wide:
            return "side"
        if nose.valid and nose.pixel_x is not None:
            left = min(left_shoulder.pixel_x, right_shoulder.pixel_x)
            right = max(left_shoulder.pixel_x, right_shoulder.pixel_x)
            if left <= nose.pixel_x <= right:
                return "front"
        return "back"

    def _analyze_front(self, features: PoseFeatures) -> PostureAssessment:
        head = self._assess_head_drop(features, "正面")
        torso = self._assess_visible_tilt(features, "正面")
        return PostureAssessment(head, torso, None, "按正面视角判断", "front")

    def _analyze_back(self, features: PoseFeatures) -> PostureAssessment:
        head = self._assess_head_drop(features, "背面")
        torso = self._assess_visible_tilt(features, "背面")
        return PostureAssessment(head, torso, None, "按背面视角判断", "back")

    def _analyze_top(self, features: PoseFeatures) -> PostureAssessment:
        head = self._assess_top_head(features)
        torso = self._assess_top_torso(features)
        return PostureAssessment(head, torso, None, "按俯视视角判断", "top")

    def _assess_head_drop(self, features: PoseFeatures, view_name: str) -> PostureIndicator:
        """正面或背面：头相对双肩下沉时，肩到头的仰角变小。"""
        shoulders = self._both_shoulders(features)
        if shoulders is None:
            return self._unknown("head", "度", f"{view_name}需要看到双肩")
        head_point = self._head_point(features)
        if head_point is None:
            reason = "背面未看到可靠的耳朵" if view_name == "背面" else "正面未看到可靠的耳朵或鼻子"
            return self._unknown("head", "度", reason)
        width = math.hypot(
            shoulders[1].pixel_x - shoulders[0].pixel_x,
            shoulders[1].pixel_y - shoulders[0].pixel_y,
        )
        if width < 8:
            return self._unknown("head", "度", "肩宽过小")
        shoulder_y = (shoulders[0].pixel_y + shoulders[1].pixel_y) / 2
        height = shoulder_y - head_point[1]
        angle = math.degrees(math.atan2(max(height, 0.0), width))
        return self._classify(
            "head",
            angle,
            "度",
            angle < 28.0,
            enter_threshold=28.0,
            recover_threshold=32.0,
            lower_is_worse=True,
        )

    def _assess_visible_tilt(self, features: PoseFeatures, view_name: str) -> PostureIndicator:
        """正面或背面能看到的是肩相对髋的左右倾斜，不是侧面的前倾角。"""
        shoulder = features.shoulder_midpoint
        hip = features.hip_midpoint
        if not shoulder.valid or not hip.valid:
            return self._unknown("torso", "度", f"{view_name}需要看到双肩和双髋")
        if None in (shoulder.pixel_x, shoulder.pixel_y, hip.pixel_x, hip.pixel_y):
            return self._unknown("torso", "度", "躯干指标无效")
        vertical = hip.pixel_y - shoulder.pixel_y
        if vertical <= 1:
            return self._unknown("torso", "度", "躯干尺度过小")
        tilt = math.degrees(math.atan2(abs(shoulder.pixel_x - hip.pixel_x), vertical))
        return self._classify(
            "torso",
            tilt,
            "度",
            tilt > 15.0,
            enter_threshold=15.0,
            recover_threshold=8.0,
            lower_is_worse=False,
        )

    def _assess_top_head(self, features: PoseFeatures) -> PostureIndicator:
        shoulders = self._both_shoulders(features)
        nose = self._point(features, "nose")
        if shoulders is None:
            return self._unknown("head", "倍肩宽", "俯视需要看到双肩")
        if not nose.valid or nose.pixel_x is None or nose.pixel_y is None:
            return self._unknown("head", "倍肩宽", "俯视需要看到鼻子")
        width = math.hypot(
            shoulders[1].pixel_x - shoulders[0].pixel_x,
            shoulders[1].pixel_y - shoulders[0].pixel_y,
        )
        if width < 8:
            return self._unknown("head", "倍肩宽", "肩宽过小")
        distance = _point_line_distance(
            nose.pixel_x,
            nose.pixel_y,
            shoulders[0].pixel_x,
            shoulders[0].pixel_y,
            shoulders[1].pixel_x,
            shoulders[1].pixel_y,
        )
        ratio = distance / width
        return self._classify(
            "head",
            ratio,
            "倍肩宽",
            ratio > 0.42,
            enter_threshold=0.42,
            recover_threshold=0.32,
            lower_is_worse=False,
        )

    def _assess_top_torso(self, features: PoseFeatures) -> PostureIndicator:
        shoulders = self._both_shoulders(features)
        shoulder = features.shoulder_midpoint
        hip = features.hip_midpoint
        if shoulders is None or not shoulder.valid or not hip.valid:
            return self._unknown("torso", "倍肩宽", "俯视需要看到双肩和双髋")
        if None in (shoulder.pixel_x, shoulder.pixel_y, hip.pixel_x, hip.pixel_y):
            return self._unknown("torso", "倍肩宽", "躯干指标无效")
        width = math.hypot(
            shoulders[1].pixel_x - shoulders[0].pixel_x,
            shoulders[1].pixel_y - shoulders[0].pixel_y,
        )
        if width < 8:
            return self._unknown("torso", "倍肩宽", "肩宽过小")
        # 俯视时肩中点和髋中点的距离本身就会随坐姿前后移动，不能再拿它当躯干长度去除。
        ratio = math.hypot(shoulder.pixel_x - hip.pixel_x, shoulder.pixel_y - hip.pixel_y) / width
        return self._classify(
            "torso",
            ratio,
            "倍肩宽",
            ratio > 1.20,
            enter_threshold=1.20,
            recover_threshold=0.95,
            lower_is_worse=False,
        )

    def _both_shoulders(self, features: PoseFeatures):
        left = self._point(features, "left_shoulder")
        right = self._point(features, "right_shoulder")
        if not left.valid or not right.valid:
            return None
        if None in (left.pixel_x, left.pixel_y, right.pixel_x, right.pixel_y):
            return None
        return left, right

    def _head_point(self, features: PoseFeatures) -> tuple[float, float] | None:
        ears = []
        for name in ("left_ear", "right_ear"):
            ear = self._point(features, name)
            if ear.valid and ear.pixel_x is not None and ear.pixel_y is not None:
                ears.append(ear)
        if ears:
            return (
                sum(ear.pixel_x for ear in ears) / len(ears),
                sum(ear.pixel_y for ear in ears) / len(ears),
            )
        nose = self._point(features, "nose")
        if nose.valid and nose.pixel_x is not None and nose.pixel_y is not None:
            return nose.pixel_x, nose.pixel_y
        return None

    def _assess_head(self, features, pair, torso_length, facing_sign) -> PostureIndicator:
        if pair is None:
            return self._unknown("head", "度", "没有可靠的同侧耳朵和肩膀")
        _side, ear, shoulder = pair
        if torso_length is None:
            return self._unknown(
                "head",
                "度",
                "缺少躯干尺度",
                (self._used(ear), self._used(shoulder)),
            )
        if torso_length < 1:
            return self._unknown(
                "head",
                "度",
                "躯干尺度过小",
                (self._used(ear), self._used(shoulder)),
            )
        if facing_sign is None:
            return self._unknown(
                "head",
                "度",
                "方向无法可靠判断",
                (self._used(ear), self._used(shoulder), self._used(self._point(features, "nose"))),
            )
        if None in (ear.pixel_x, ear.pixel_y, shoulder.pixel_x, shoulder.pixel_y):
            return self._unknown("head", "度", "头部指标无效", (self._used(ear), self._used(shoulder)))

        # 图像 y 向下。耳朵在肩膀上方时竖直分量为正。沿面朝方向的水平分量越大、竖直分量越小，夹角越小。
        forward = (ear.pixel_x - shoulder.pixel_x) * facing_sign
        vertical = shoulder.pixel_y - ear.pixel_y
        angle = math.degrees(math.atan2(vertical, forward))
        if not math.isfinite(angle):
            return self._unknown("head", "度", "头部指标无效", (self._used(ear), self._used(shoulder)))
        return self._classify(
            "head",
            angle,
            "度",
            angle < self.head_forward_angle_threshold,
            (self._used(ear), self._used(shoulder)),
        )

    def _assess_torso(self, features, facing_sign) -> PostureIndicator:
        angle = features.torso_angle
        used = self._torso_landmarks(features)
        if not angle.valid or angle.degrees is None:
            reason = angle.invalid_reason or "躯干方向无效"
            return self._unknown("torso", "度", reason, used)
        if facing_sign is None:
            return self._unknown("torso", "度", "方向无法可靠判断", used)

        deviation = wrap_degrees(angle.degrees - 90.0)
        forward = deviation * facing_sign
        if not math.isfinite(forward):
            return self._unknown("torso", "度", "躯干指标无效", used)
        return self._classify(
            "torso",
            forward,
            "度",
            forward > self.torso_forward_degrees_threshold,
            used,
        )

    def _resolve_facing(self, features, pair, torso_length) -> tuple[int | None, str]:
        if self.facing_mode == _FACING_RIGHT:
            return 1, "使用配置的画面右侧朝向"
        if self.facing_mode == _FACING_LEFT:
            return -1, "使用配置的画面左侧朝向"
        if self.facing_mode != _FACING_AUTO:
            return None, "朝向配置无效"
        if pair is None:
            return None, "方向无法可靠判断"
        if torso_length is None or torso_length < 1:
            return None, "方向无法可靠判断"

        ear = pair[1]
        nose = self._point(features, "nose")
        if (
            not nose.valid
            or nose.pixel_x is None
            or nose.pixel_y is None
            or ear.pixel_x is None
            or ear.pixel_y is None
        ):
            return None, "方向无法可靠判断"
        # 用两点距离，而不是只用水平距离。侧面低头时水平间隔会变小，竖直间隔仍能说明不是正面。
        separation = math.hypot(nose.pixel_x - ear.pixel_x, nose.pixel_y - ear.pixel_y) / torso_length
        if separation < self.min_facing_separation_ratio:
            return None, "方向无法可靠判断"
        if nose.pixel_x > ear.pixel_x:
            return 1, "按鼻子相对耳朵的位置估计为朝画面右侧"
        if nose.pixel_x < ear.pixel_x:
            return -1, "按鼻子相对耳朵的位置估计为朝画面左侧"
        return None, "方向无法可靠判断"

    def _select_pair(self, features):
        candidates = []
        for side, ear_name, shoulder_name in _SIDE_PAIRS:
            ear = self._point(features, ear_name)
            shoulder = self._point(features, shoulder_name)
            if not ear.valid or not shoulder.valid:
                continue
            if ear.pixel_x is None or shoulder.pixel_x is None:
                continue
            pair_score = min(self._confidence(ear), self._confidence(shoulder))
            ear_score = self._confidence(ear)
            candidates.append((pair_score, ear_score, side, ear, shoulder))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        _pair_score, _ear_score, side, ear, shoulder = candidates[0]
        return side, ear, shoulder

    def _torso_length(self, features) -> float | None:
        shoulder = features.shoulder_midpoint
        hip = features.hip_midpoint
        if not shoulder.valid or not hip.valid:
            return None
        if None in (shoulder.pixel_x, shoulder.pixel_y, hip.pixel_x, hip.pixel_y):
            return None
        return math.hypot(hip.pixel_x - shoulder.pixel_x, hip.pixel_y - shoulder.pixel_y)

    def _torso_landmarks(self, features) -> tuple[UsedLandmark, ...]:
        names = ("left_shoulder", "right_shoulder", "left_hip", "right_hip")
        return tuple(self._used(self._point(features, name)) for name in names)

    def _classify(
        self,
        name,
        value,
        unit,
        suspected,
        landmarks=(),
        enter_threshold=None,
        recover_threshold=None,
        lower_is_worse=False,
    ) -> PostureIndicator:
        state = STATE_SUSPECTED if suspected else STATE_NORMAL
        return PostureIndicator(
            name,
            value,
            unit,
            state,
            True,
            "",
            landmarks,
            enter_threshold,
            recover_threshold,
            lower_is_worse,
        )

    def _unknown(self, name, unit, reason, landmarks=()) -> PostureIndicator:
        return PostureIndicator(name, None, unit, STATE_UNKNOWN, False, reason, landmarks)

    @staticmethod
    def _point(features, name) -> LandmarkPoint:
        point = features.landmarks.get(name)
        if point is None:
            return LandmarkPoint(name, None, None, None, None, None, None, False, "关键点缺失")
        return point

    @staticmethod
    def _used(point: LandmarkPoint) -> UsedLandmark:
        return UsedLandmark(point.name, point.visibility, point.presence, point.valid)

    @staticmethod
    def _confidence(point: LandmarkPoint) -> float:
        scores = [value for value in (point.visibility, point.presence) if value is not None]
        if not scores:
            return 1.0
        return min(scores)


def _point_line_distance(px, py, x1, y1, x2, y2) -> float:
    """点到肩线的距离。俯视时用来看鼻子离开双肩有多远。"""
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 1:
        return 0.0
    return abs(dy * px - dx * py + x2 * y1 - y2 * x1) / length


def wrap_degrees(angle: float) -> float:
    """把角度折回 (-180, 180]，避免跨越正负 180° 时偏离量跳变。"""
    wrapped = (angle + 180.0) % 360.0 - 180.0
    if wrapped <= -180.0:
        return 180.0
    return wrapped
