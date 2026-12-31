"""界面上的提醒开关。

开关不修改提醒服务的冷却规则。提醒服务先决定这次是否允许出声，
界面线程再按开关决定是否播放。关闭开关不会改变坐姿状态。
"""

from dataclasses import dataclass

from config.settings import SEDENTARY_REMINDER_ENABLED
from services.reminder_service import HEAD_FORWARD, TORSO_FORWARD, ReminderDecision


@dataclass(frozen=True)
class ReminderPreferences:
    """头部、躯干和久坐提醒是否允许播放。"""

    head_enabled: bool = True
    torso_enabled: bool = True
    sedentary_enabled: bool = SEDENTARY_REMINDER_ENABLED


def reminder_allowed(decision: ReminderDecision, preferences: ReminderPreferences) -> bool:
    """冷却或状态不允许时，开关不能把这一次改成出声。"""
    if not decision.allowed:
        return False
    if decision.kind == HEAD_FORWARD:
        return preferences.head_enabled
    if decision.kind == TORSO_FORWARD:
        return preferences.torso_enabled
    return False
