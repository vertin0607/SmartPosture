"""视频区域在没有画面时显示的说明。"""

NOTICE_NOT_STARTED = "画面尚未启动。请选择来源，然后点击开始监测。"
NOTICE_OPENING = "正在打开画面…"
NOTICE_NO_PERSON = "未检测到人体，请调整坐姿或摄像头位置。"
NOTICE_INSUFFICIENT_LANDMARKS = "人体关键点不足，请确保头部、肩部和髋部完整进入画面。"
NOTICE_WORKER_PENDING = "监测状态已切换。摄像头线程尚未接入，当前不会打开摄像头或进行姿态推理。"
NOTICE_PAUSED = "监测已暂停。本次累计已清除，恢复后重新计时。"
