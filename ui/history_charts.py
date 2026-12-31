"""把统计结果画成图。没有记录的日期不会被补出来。"""

from matplotlib import rcParams

from database.models import HistorySummary

rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
rcParams["axes.unicode_minus"] = False


def draw_duration_chart(axis, summary: HistorySummary) -> None:
    """每日监测时长。纵轴单位是秒。"""
    axis.clear()
    axis.set_title("每日监测时长")
    axis.set_xlabel("日期")
    axis.set_ylabel("监测时长（秒）")
    if not summary.daily_durations:
        axis.set_xlim(0, 1)
        axis.set_ylim(0, 1)
        return
    days = [item.day for item in summary.daily_durations]
    values = [item.duration_seconds for item in summary.daily_durations]
    axis.bar(days, values, color="#2563EB")
    axis.tick_params(axis="x", labelrotation=30)


def draw_posture_chart(axis, summary: HistorySummary) -> None:
    """每日头部和躯干进入异常的次数。"""
    axis.clear()
    axis.set_title("每日异常事件")
    axis.set_xlabel("日期")
    axis.set_ylabel("异常次数（次）")
    if not summary.daily_posture:
        axis.set_xlim(0, 1)
        axis.set_ylim(0, 1)
        return
    days = [item.day for item in summary.daily_posture]
    positions = list(range(len(days)))
    width = 0.38
    head = [item.head_count for item in summary.daily_posture]
    torso = [item.torso_count for item in summary.daily_posture]
    axis.bar([item - width / 2 for item in positions], head, width=width, label="头部", color="#B91C1C")
    axis.bar([item + width / 2 for item in positions], torso, width=width, label="躯干", color="#C2410C")
    axis.set_xticks(positions)
    axis.set_xticklabels(days)
    axis.legend()
    axis.tick_params(axis="x", labelrotation=30)
