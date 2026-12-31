"""颈部活动服务测试。时间都由手工时间戳推进，不休眠，也不打开设备。"""

import math

import pytest

from services.neck_exercise_service import (
    COMPLETED,
    COMPLETION_MESSAGE,
    IDLE,
    PAUSED,
    RUNNING,
    NeckExercise,
    NeckExerciseService,
    default_exercises,
)


def _short_service() -> NeckExerciseService:
    return NeckExerciseService(
        (
            NeckExercise("甲", "说明甲", 10),
            NeckExercise("乙", "说明乙", 5),
            NeckExercise("丙", "说明丙", 8),
        )
    )


def _begin(service: NeckExerciseService, timestamp: float = 0.0):
    service.start()
    return service.update(timestamp)


def test_initial_state_is_idle():
    service = NeckExerciseService()
    snapshot = service.snapshot()
    assert snapshot.state == IDLE
    assert snapshot.exercise_index == -1
    assert snapshot.completed is False
    assert snapshot.remaining_seconds == 0
    assert snapshot.entered_new_exercise is False
    assert snapshot.step_text == "未开始"
    assert "缓慢转头" in snapshot.instruction


def test_default_plan_matches_the_gentle_routine():
    exercises = default_exercises()
    assert [item.name for item in exercises] == [
        "自然放松",
        "缓慢转头",
        "轻柔侧倾",
        "肩部放松",
        "自然放松",
    ]
    assert [item.duration_seconds for item in exercises] == [15.0, 20.0, 20.0, 20.0, 15.0]
    assert "不要用手强行拉扯" in exercises[2].instruction
    assert exercises[0].instruction != exercises[4].instruction


def test_start_enters_the_first_exercise():
    service = _short_service()
    snapshot = service.start()
    assert snapshot.state == RUNNING
    assert snapshot.exercise_index == 0
    assert snapshot.name == "甲"
    assert snapshot.instruction == "说明甲"
    assert snapshot.duration_seconds == 10
    assert snapshot.remaining_seconds == 10
    assert snapshot.step_text == "第 1 / 3 项"
    assert snapshot.progress_text == "整体进度 1 / 3"
    assert snapshot.entered_new_exercise is True
    assert snapshot.completed is False


def test_remaining_time_follows_the_monotonic_gap():
    service = _short_service()
    _begin(service, 100)
    snapshot = service.update(104)
    assert snapshot.remaining_seconds == pytest.approx(6)
    assert snapshot.exercise_index == 0
    assert snapshot.entered_new_exercise is False


def test_reaching_duration_advances_to_the_next_exercise():
    service = _short_service()
    _begin(service, 0)
    snapshot = service.update(10)
    assert snapshot.state == RUNNING
    assert snapshot.exercise_index == 1
    assert snapshot.name == "乙"
    assert snapshot.remaining_seconds == pytest.approx(5)
    assert snapshot.entered_new_exercise is True
    assert snapshot.step_text == "第 2 / 3 项"


def test_finishing_every_exercise_enters_completed_once():
    service = _short_service()
    _begin(service, 0)
    service.update(10)
    service.update(15)
    snapshot = service.update(23)
    assert snapshot.state == COMPLETED
    assert snapshot.completed is True
    assert snapshot.remaining_seconds == 0
    assert snapshot.completion_text == COMPLETION_MESSAGE
    assert snapshot.progress_text == "整体进度 3 / 3"
    assert snapshot.entered_new_exercise is False
    later = service.update(100)
    assert later.state == COMPLETED
    assert later.exercise_index == 2
    assert later.completion_text == COMPLETION_MESSAGE


def test_pause_stops_the_countdown():
    service = _short_service()
    _begin(service, 0)
    paused = service.pause(4)
    assert paused.state == PAUSED
    assert paused.remaining_seconds == pytest.approx(6)
    held = service.update(50)
    assert held.state == PAUSED
    assert held.remaining_seconds == pytest.approx(6)
    assert held.exercise_index == 0


def test_resume_continues_the_previous_remaining_time():
    service = _short_service()
    _begin(service, 0)
    service.pause(4)
    resumed = service.resume(40)
    assert resumed.state == RUNNING
    assert resumed.remaining_seconds == pytest.approx(6)
    continued = service.update(43)
    assert continued.remaining_seconds == pytest.approx(3)
    assert continued.exercise_index == 0


def test_skip_moves_to_the_next_exercise():
    service = _short_service()
    _begin(service, 2)
    service.update(3)
    skipped = service.skip_current(3.5)
    assert skipped.state == RUNNING
    assert skipped.exercise_index == 1
    assert skipped.name == "乙"
    assert skipped.remaining_seconds == pytest.approx(5)
    assert skipped.entered_new_exercise is True
    later = service.update(4.5)
    assert later.remaining_seconds == pytest.approx(4)
    assert later.exercise_index == 1


def test_skipping_the_last_exercise_completes():
    service = _short_service()
    _begin(service, 0)
    service.skip_current(1)
    service.skip_current(2)
    finished = service.skip_current(3)
    assert finished.state == COMPLETED
    assert finished.completed is True
    assert finished.remaining_seconds == 0
    assert finished.completion_text == COMPLETION_MESSAGE


def test_stop_returns_to_idle():
    service = _short_service()
    _begin(service, 0)
    service.update(3)
    stopped = service.stop()
    assert stopped.state == IDLE
    assert stopped.exercise_index == -1
    assert stopped.remaining_seconds == 0
    assert stopped.completed is False
    assert stopped.name == "未开始"
    assert service.update(20).state == IDLE


def test_completed_session_does_not_restart_by_itself():
    service = _short_service()
    _begin(service, 0)
    service.update(30)
    assert service.snapshot().state == COMPLETED
    assert service.update(80).state == COMPLETED
    assert service.snapshot().exercise_index == 2


def test_uneven_timestamps_use_the_actual_gap():
    service = _short_service()
    _begin(service, 1)
    assert service.update(1.4).remaining_seconds == pytest.approx(9.6)
    snapshot = service.update(7.9)
    assert snapshot.exercise_index == 0
    assert snapshot.remaining_seconds == pytest.approx(3.1)


def test_one_large_gap_advances_across_exercises():
    service = _short_service()
    _begin(service, 0)
    snapshot = service.update(12)
    assert snapshot.exercise_index == 1
    assert snapshot.name == "乙"
    assert snapshot.remaining_seconds == pytest.approx(3)
    assert snapshot.entered_new_exercise is True


def test_reversed_timestamp_does_not_advance():
    service = _short_service()
    _begin(service, 10)
    service.update(14)
    reversed_snapshot = service.update(13)
    assert reversed_snapshot.reason == "时间戳倒退"
    assert reversed_snapshot.exercise_index == 0
    assert reversed_snapshot.remaining_seconds == pytest.approx(6)
    assert reversed_snapshot.state == RUNNING
    continued = service.update(16)
    assert continued.remaining_seconds == pytest.approx(4)


def test_invalid_timestamp_keeps_the_current_progress():
    service = _short_service()
    _begin(service, 0)
    service.update(2)
    for bad in (True, "10", None, math.nan, math.inf, -math.inf):
        snapshot = service.update(bad)
        assert snapshot.reason == "时间戳无效"
        assert snapshot.state == RUNNING
        assert snapshot.exercise_index == 0
        assert snapshot.remaining_seconds == pytest.approx(8)
        assert snapshot.remaining_seconds >= 0
    paused = service.pause(math.nan)
    assert paused.state == RUNNING
    assert paused.remaining_seconds == pytest.approx(8)


def test_repeated_pause_resume_and_stop_are_stable():
    service = _short_service()
    assert service.pause(1).state == IDLE
    assert service.resume(1).state == IDLE
    assert service.stop().state == IDLE
    assert service.skip_current(1).state == IDLE

    _begin(service, 0)
    service.pause(2)
    again = service.pause(9)
    assert again.state == PAUSED
    assert again.remaining_seconds == pytest.approx(8)
    service.resume(9)
    second_resume = service.resume(12)
    assert second_resume.state == RUNNING
    assert second_resume.remaining_seconds == pytest.approx(8)
    service.stop()
    assert service.stop().state == IDLE
    assert service.skip_current(30).state == IDLE


def test_a_new_round_discards_the_previous_round():
    service = _short_service()
    _begin(service, 0)
    service.update(6)
    service.pause(7)
    restarted = service.start()
    assert restarted.state == RUNNING
    assert restarted.exercise_index == 0
    assert restarted.remaining_seconds == pytest.approx(10)
    assert restarted.completed is False
    assert restarted.reason == ""
    anchored = service.update(0)
    assert anchored.exercise_index == 0
    assert anchored.remaining_seconds == pytest.approx(10)
    assert service.update(1).remaining_seconds == pytest.approx(9)

    service.update(30)
    assert service.snapshot().state == COMPLETED
    service.start()
    assert service.snapshot().state == RUNNING
    assert service.snapshot().completion_text == ""
    assert service.snapshot().exercise_index == 0


def test_skip_while_paused_keeps_the_session_paused():
    service = _short_service()
    _begin(service, 0)
    service.pause(1)
    skipped = service.skip_current(5)
    assert skipped.state == PAUSED
    assert skipped.name == "乙"
    assert skipped.remaining_seconds == pytest.approx(5)
    assert service.update(20).remaining_seconds == pytest.approx(5)
    service.resume(20)
    assert service.update(22).remaining_seconds == pytest.approx(3)


def test_empty_plan_is_rejected():
    with pytest.raises(ValueError):
        NeckExerciseService(())
