"""久坐计时测试。使用手动时间戳，不打开摄像头，也不播放声音。"""

import math
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import SEDENTARY_REMINDER_INTERVAL_SECONDS  # noqa: E402
from services.sedentary_service import (  # noqa: E402
    SEDENTARY,
    SEDENTARY_MESSAGE,
    SedentaryService,
    should_play_sedentary_alert,
)


def _service(interval: float = 100.0) -> SedentaryService:
    service = SedentaryService(interval)
    service.start()
    return service


def test_initial_elapsed_time_is_zero():
    """初始累计时间为 0。"""
    snapshot = SedentaryService().snapshot()
    assert snapshot.elapsed_seconds == 0
    assert snapshot.remaining_seconds == SEDENTARY_REMINDER_INTERVAL_SECONDS
    assert snapshot.session_open is False
    assert _service().snapshot().elapsed_seconds == 0


def test_presence_accumulates_elapsed_time():
    """检测到人体后按时间戳之差累计。"""
    service = _service()
    service.update(True, 0)
    snapshot = service.update(True, 10)
    assert snapshot.elapsed_seconds == 10
    assert snapshot.remaining_seconds == 90
    assert snapshot.status_text == "正在累计"


def test_absence_pauses_accumulation():
    """人体离开画面时，离开期间的时间不计入。"""
    service = _service()
    service.update(True, 0)
    service.update(True, 10)
    service.update(False, 40)
    snapshot = service.update(False, 80)
    assert snapshot.elapsed_seconds == 10
    assert snapshot.status_text == "等待检测到人体"


def test_presence_resumes_previous_elapsed_time():
    """再次检测到人体后，从原来的累计时间继续。"""
    service = _service()
    service.update(True, 0)
    service.update(True, 10)
    service.update(False, 40)
    service.update(True, 50)
    snapshot = service.update(True, 55)
    assert snapshot.elapsed_seconds == 15


def test_unknown_posture_is_not_required_for_timing():
    """服务不读取头部和躯干状态。只要检测到人体就累计。"""
    service = _service()
    service.update(True, 0)
    snapshot = service.update(True, 6)
    assert snapshot.elapsed_seconds == 6
    assert snapshot.person_present is True


def test_no_person_does_not_accumulate():
    """完全没有检测到人体时不累计。"""
    service = _service()
    snapshot = service.update(False, 30)
    assert snapshot.elapsed_seconds == 0
    assert snapshot.person_present is False


def test_monitoring_pause_does_not_accumulate():
    """暂停监测时，即使人还在画面中也不累计。"""
    service = _service()
    service.update(True, 0)
    service.update(True, 10)
    service.pause()
    snapshot = service.update(True, 100)
    assert snapshot.elapsed_seconds == 10
    assert snapshot.status_text == "监测已暂停"
    assert snapshot.event is None


def test_resume_continues_previous_elapsed_time():
    """恢复监测后继续累计，暂停区间被跳过。"""
    service = _service()
    service.update(True, 0)
    service.update(True, 10)
    service.pause()
    service.update(True, 100)
    service.resume()
    service.update(True, 100)
    snapshot = service.update(True, 130)
    assert snapshot.elapsed_seconds == 40
    assert snapshot.status_text == "正在累计"


def test_threshold_triggers_one_alert_at_45_minutes():
    """达到默认 45 分钟时触发一次提醒。"""
    service = SedentaryService()
    service.start()
    service.update(True, 0)
    before = service.update(True, SEDENTARY_REMINDER_INTERVAL_SECONDS - 0.1)
    assert before.event is None
    assert before.alerted is False
    triggered = service.update(True, SEDENTARY_REMINDER_INTERVAL_SECONDS)
    assert triggered.event is not None
    assert triggered.event.kind == SEDENTARY
    assert triggered.event.message == SEDENTARY_MESSAGE
    assert triggered.event.timestamp == SEDENTARY_REMINDER_INTERVAL_SECONDS
    assert triggered.event.elapsed_seconds == SEDENTARY_REMINDER_INTERVAL_SECONDS
    assert triggered.alert_text == SEDENTARY_MESSAGE
    assert triggered.remaining_seconds == 0


def test_time_before_threshold_does_not_alert():
    """阈值之前不触发提醒。"""
    service = _service(50)
    service.update(True, 0)
    snapshot = service.update(True, 49.9)
    assert snapshot.event is None
    assert snapshot.alerted is False
    assert math.isclose(snapshot.remaining_seconds, 0.1)


def test_same_cycle_does_not_repeat_the_alert():
    """同一个计时周期只提醒一次。"""
    service = _service(10)
    service.update(True, 0)
    first = service.update(True, 10)
    second = service.update(True, 25)
    assert first.event is not None
    assert second.event is None
    assert second.alerted is True
    assert second.elapsed_seconds == 25
    assert second.remaining_seconds == 0


def test_acknowledge_activity_resets_the_cycle():
    """用户确认活动后清零，并可以再次累计。"""
    service = _service(10)
    service.update(True, 0)
    service.update(True, 10)
    reset = service.acknowledge_activity()
    assert reset.elapsed_seconds == 0
    assert reset.alerted is False
    assert reset.alert_text == ""
    assert reset.status_text == "已重新计时"
    service.update(True, 10)
    snapshot = service.update(True, 14)
    assert snapshot.elapsed_seconds == 4
    assert snapshot.event is None


def test_new_cycle_can_alert_again():
    """清零后的新周期可以再次提醒。"""
    service = _service(10)
    service.update(True, 0)
    service.update(True, 10)
    service.acknowledge_activity()
    service.update(True, 10)
    again = service.update(True, 20)
    assert again.event is not None
    assert again.event.elapsed_seconds == 10


def test_disabled_switch_does_not_play_sound():
    """久坐提醒关闭时不播放声音。"""
    service = _service(10)
    service.update(True, 0)
    event = service.update(True, 10).event
    assert should_play_sedentary_alert(False, event) is False
    assert should_play_sedentary_alert(True, event) is True
    assert should_play_sedentary_alert(True, None) is False


def test_uneven_timestamps_accumulate_the_real_gap():
    """不均匀时间戳按实际间隔累计。"""
    service = _service()
    service.update(True, 0)
    service.update(True, 0.2)
    service.update(True, 10)
    snapshot = service.update(True, 10.5)
    assert snapshot.elapsed_seconds == 10.5


def test_reversed_or_invalid_timestamp_does_not_change_elapsed_time():
    """时间戳倒退或无效时不推进计时。"""
    service = _service()
    service.update(True, 0)
    service.update(True, 10)
    reversed_snapshot = service.update(True, 9)
    invalid_snapshot = service.update(True, float("nan"))
    boolean_snapshot = service.update(True, True)  # type: ignore[arg-type]
    following = service.update(True, 12)
    assert reversed_snapshot.reason == "时间戳倒退"
    assert reversed_snapshot.elapsed_seconds == 10
    assert invalid_snapshot.reason == "时间戳无效"
    assert boolean_snapshot.reason == "时间戳无效"
    assert following.elapsed_seconds == 12
    assert following.event is None


def test_stop_then_start_counts_from_zero():
    """停止后重新开始，从 0 计时。"""
    service = _service(10)
    service.update(True, 0)
    service.update(True, 8)
    stopped = service.stop()
    assert stopped.elapsed_seconds == 0
    assert stopped.session_open is False
    assert stopped.status_text == "未启动"
    service.start()
    service.update(True, 100)
    snapshot = service.update(True, 103)
    assert snapshot.elapsed_seconds == 3
    assert snapshot.event is None
