"""把已有模块的结果整理成界面文字。

这里只读取状态机和单帧指标里已经算好的字段，不重新判断前倾，也不累计时间。
"""

from dataclasses import dataclass

from core.posture_analyzer import PostureIndicator
from core.posture_state_machine import (
    STATUS_LABELS,
    TRACK_ABNORMAL,
    TRACK_SUSPECTED,
    ChannelState,
)

STATUS_COLORS = {
    "NORMAL": "#15803D",
    "SUSPECTED": "#C2410C",
    "ABNORMAL": "#B91C1C",
    "UNKNOWN": "#64748B",
}

_PLACEHOLDER = "—"
_TIMING_STATUSES = (TRACK_SUSPECTED, TRACK_ABNORMAL)


@dataclass(frozen=True)
class ChannelDisplay:
    """一张状态卡片需要的文字。"""

    status_code: str
    status_text: str
    metric_text: str
    elapsed_text: str
    color: str


def format_channel(
    state: ChannelState,
    indicator: PostureIndicator | None,
) -> ChannelDisplay:
    """整理一个部位的显示内容。持续时间直接使用状态机给出的 elapsed_seconds。"""
    status_text = STATUS_LABELS.get(state.status, state.status)
    if state.status in _TIMING_STATUSES:
        elapsed_text = f"{state.elapsed_seconds:.1f} 秒"
    else:
        elapsed_text = _PLACEHOLDER
    return ChannelDisplay(
        status_code=state.status,
        status_text=status_text,
        metric_text=format_metric(indicator),
        elapsed_text=elapsed_text,
        color=STATUS_COLORS.get(state.status, STATUS_COLORS["UNKNOWN"]),
    )


def format_metric(indicator: PostureIndicator | None) -> str:
    """无效或缺失的指标显示为占位符，避免把无效数字当成测量值。"""
    if indicator is None or not indicator.valid or indicator.value is None:
        return _PLACEHOLDER
    number = f"{indicator.value:.2f}"
    if indicator.unit:
        return f"{number} {indicator.unit}"
    return number
