"""主窗口使用的统一样式。只描述外观，不包含业务判断。"""

APP_STYLE = """
QMainWindow, QWidget#root {
    background: #F3F6FB;
    color: #1F2A37;
    font-family: "Microsoft YaHei";
    font-size: 14px;
}
QFrame#header, QFrame#footer, QFrame#statusCard {
    background: #FFFFFF;
    border: 1px solid #E5EAF1;
    border-radius: 12px;
}
QLabel#title {
    font-size: 22px;
    font-weight: 700;
    color: #1D4ED8;
}
QLabel#subtitle, QLabel#hint, QLabel#metricCaption, QLabel#elapsedCaption {
    color: #64748B;
}
QLabel#sessionStatus, QLabel#sedentaryStatus {
    font-size: 14px;
    font-weight: 700;
    color: #1D4ED8;
}
QLabel#sedentaryAlert {
    color: #B91C1C;
    font-weight: 700;
}
QLabel#postureReminder {
    background: #FFF7ED;
    color: #9A3412;
    border: 1px solid #FDBA74;
    border-radius: 8px;
    padding: 10px 14px;
    font-weight: 700;
}
QLabel#neckStatus, QLabel#neckName {
    font-size: 14px;
    font-weight: 700;
    color: #1D4ED8;
}
QLabel#neckSafety {
    color: #64748B;
}
QLabel#neckCompletion {
    color: #15803D;
    font-weight: 700;
}
QLabel#statsError, QLabel#historyWarning {
    color: #B91C1C;
    font-weight: 700;
}
QScrollArea#sideScroll {
    border: none;
    background: transparent;
}
QFrame#videoFrame {
    background: #E8EEF7;
    border: 1px solid #D5DEEA;
    border-radius: 12px;
}
QLabel#videoMessage {
    color: #334155;
    font-size: 16px;
}
QLabel#cardTitle {
    font-size: 16px;
    font-weight: 700;
    color: #1F2A37;
}
QPushButton {
    background: #FFFFFF;
    color: #1F2A37;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 8px 18px;
    min-width: 96px;
    min-height: 36px;
}
QPushButton#startButton {
    background: #2563EB;
    color: #FFFFFF;
    border: none;
}
QPushButton#startButton:disabled {
    background: #E5E7EB;
    color: #94A3B8;
}
QPushButton:disabled {
    background: #E5E7EB;
    color: #94A3B8;
}
QCheckBox {
    spacing: 8px;
}
"""
