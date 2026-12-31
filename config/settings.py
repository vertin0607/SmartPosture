"""项目统一配置。

路径都从当前文件位置推导，不写死某个 Windows 用户目录。
"""

from pathlib import Path

# config/settings.py 的上两级目录就是项目根目录。
PROJECT_ROOT = Path(__file__).resolve().parents[1]

PROJECT_NAME = "SmartPosture"
PROJECT_FULL_NAME = "基于 MediaPipe 的智能坐姿监测与健康提醒系统"
PROJECT_ENGLISH_NAME = "Smart Posture Guardian"
PROJECT_VERSION = "0.1.0"

# 运行期目录和文件。日志目录、数据库文件都放在项目内，便于课程作业提交和迁移。
LOG_DIR = PROJECT_ROOT / "logs"
LOG_FILE_NAME = "smartposture.log"
DATABASE_PATH = PROJECT_ROOT / "data" / "smartposture.db"

# 默认使用系统第一个摄像头。后续阶段再允许用户修改。
DEFAULT_CAMERA_INDEX = 0

# 预览送往界面的最短间隔，单位秒。约 20 帧每秒。推理本身不按这个间隔降频。
PREVIEW_FRAME_INTERVAL_SECONDS = 0.05

# MediaPipe 0.10 使用 Pose Landmarker 任务文件，安装包内不再附带旧的 solutions.pose。
POSE_MODEL_PATH = PROJECT_ROOT / "resources" / "models" / "pose_landmarker_lite.task"

# 颈部活动指导视频。播放时显示在监测画面区域，不替代坐姿判断。
NECK_EXERCISE_VIDEO = PROJECT_ROOT / "resources" / "exercises" / "neck_exercise.mp4"

# visibility 或 presence 低于该值时，关键点不参与几何计算，绘制时也会跳过。
MIN_LANDMARK_CONFIDENCE = 0.5

# 头部前倾、躯干前倾等不良姿态持续达到该秒数后，才记为一次异常。
DEFAULT_ABNORMAL_DURATION_SECONDS = 10

# 连续使用电脑达到该分钟数后，触发久坐提醒。
DEFAULT_SEDENTARY_REMINDER_MINUTES = 45

# 有效监测累计达到该秒数后提醒一次。只统计检测到人体的时间，45 分钟等于 2700 秒。
SEDENTARY_REMINDER_INTERVAL_SECONDS = 2700.0

# 主界面久坐提醒开关的初始值。关闭后仍会计时，但不会播放久坐提示音。
SEDENTARY_REMINDER_ENABLED = True

# 同一类提醒发出后，至少间隔该秒数才允许再次提醒，避免频繁打扰。
DEFAULT_ALERT_COOLDOWN_SECONDS = 60

# 第一版只面向固定的侧面或侧前方摄像头，预览不做水平镜像。
# image_right：人脸朝画面右侧，前倾对应图像 x 增大的方向。
# image_left：人脸朝画面左侧，前倾对应图像 x 减小的方向。
# auto：用鼻子相对所选耳朵的水平位置估计朝向；分不开正面和侧面时不做分类。
# 不能识别驱动或系统自行打开的镜像，也不是任意机位都适用。
POSTURE_FACING_MODE = "auto"

# 自动估计朝向时，鼻子与所选耳朵的像素距离至少达到躯干长度的该比例。
# 距离包含水平和竖直分量。低头时鼻子和耳朵的水平距离会缩小，只看水平距离会把侧面误判成正面。
# 无单位。低于此值视为接近正面，返回“方向无法可靠判断”。
# 这是初始工程参数，不是医学标准，也没有经过人群验证。
MIN_FACING_SEPARATION_RATIO = 0.08

# 头部前倾用同侧肩膀到耳朵的连线与水平线的夹角近似颅椎角。角度越小，头越靠前。
# 文献中颅椎角小于 50° 常作为头前倾分界。MediaPipe 没有 C7，这里用肩膀代替，不是医学测量。
HEAD_FORWARD_ANGLE_THRESHOLD = 50.0

# 躯干方向相对“竖直向下”的有符号偏离，单位为度。正值表示沿当前面朝方向前倾。
# 大于该值才把当前帧记为疑似躯干前倾。90° 的原始躯干角会先换算成偏离角，不能直接拿来比较。
# 初始工程参数，不是医学标准，也没有经过人群验证。
TORSO_FORWARD_DEGREES_THRESHOLD = 15.0

# 头部角度要回到 53° 及以上才清除累计。文献中正常头姿常从颅椎角大于 53° 起算。
# 躯干恢复阈值仍低于进入阈值。介于两条线之间时维持原状态，避免在进入线附近来回切换。
HEAD_FORWARD_RECOVERY_ANGLE = 53.0
TORSO_FORWARD_RECOVERY_DEGREES = 8.0

# 疑似前倾连续达到该秒数后，才从“正在累计”进入“持续前倾”。开发阶段先用 5 秒，可再调整。
# 计时使用单调时间戳，不按帧数估算。
HEAD_ABNORMAL_DURATION_SECONDS = 5.0
TORSO_ABNORMAL_DURATION_SECONDS = 5.0

# 不标准坐姿从开始累计起持续达到该秒数后，改为小声连续警报，直到坐姿恢复。
POSTURE_CONTINUOUS_ALARM_SECONDS = 15.0
POSTURE_CONTINUOUS_ALARM_INTERVAL_MS = 2500
POSTURE_ALARM_VOLUME = 0.18

# 已经有有效判断后，关键点短暂丢失最多保持原状态该秒数。这段时间不计入异常时长。
# 超过后才进入无法判断，并清除本次累计。还没有任何有效判断时，无法判断会直接显示。
POSTURE_UNKNOWN_GRACE_SECONDS = 1.0

# 同一部位两次持续前倾提醒之间的最短间隔，单位秒。
# 冷却只避免重复出声，不表示异常已经结束。恢复到正常后，下一次新的持续前倾可以立即提醒。
# 无法判断不会触发提醒，也不会像正常状态那样清掉冷却。
HEAD_REMINDER_COOLDOWN_SECONDS = 60.0
TORSO_REMINDER_COOLDOWN_SECONDS = 60.0

# 颈部活动指导的建议时长，单位秒。这是轻度活动提示，不是医疗处方。
NECK_RELAX_SECONDS = 15.0
NECK_TURN_SECONDS = 20.0
NECK_TILT_SECONDS = 20.0
NECK_SHOULDER_SECONDS = 20.0
NECK_FINISH_SECONDS = 15.0
