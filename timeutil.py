# timeutil.py —— 时间窗口工具：现在能不能打卡、这次打卡得几分
# 对应 Java 版的 CheckInTimeUtil。
# 所有函数都接受 now 参数（默认取当前时间），测试时可以注入假时间，不用真的等到早上六点。
from datetime import datetime

import db


def _to_minutes(hhmm):
    """把 '06:00' 这样的字符串换算成从 0 点起的分钟数，方便比较大小。"""
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def get_windows(conn):
    """从 sys_setting 读时间窗口，返回 {'morning': ('06:00', '07:10'), 'evening': ('21:30', '21:50')}。"""
    return {
        "morning": (db.get_setting(conn, "morning_start", "06:00"), db.get_setting(conn, "morning_end", "07:10")),
        "evening": (db.get_setting(conn, "evening_start", "21:30"), db.get_setting(conn, "evening_end", "21:50")),
    }


def current_slot(now=None, windows=None):
    """判断 now 落在哪个打卡时段：返回 'morning' / 'evening' / None（不在窗口内）。

    例：now=06:30 → 'morning'；now=21:40 → 'evening'；now=12:00 → None。
    """
    if now is None:
        now = datetime.now()
    if windows is None:
        windows = {"morning": ("06:00", "07:10"), "evening": ("21:30", "21:50")}
    now_minutes = now.hour * 60 + now.minute
    for slot in ("morning", "evening"):
        start, end = windows[slot]
        if _to_minutes(start) <= now_minutes <= _to_minutes(end):
            return slot
    return None


def quality_score(slot, now, window):
    """按打卡时刻在窗口内的位置线性算质量分（0-10 分）。

    规则与原系统一致：早上越早越高（窗口起点 10 分、终点 0 分），
    晚上越晚越高（窗口起点 0 分、终点 10 分）。
    例：早上窗口 06:00-07:10，06:35 打卡正好在中间，得 5.0 分。
    """
    start, end = window
    start_m = _to_minutes(start)
    end_m = _to_minutes(end)
    now_m = now.hour * 60 + now.minute
    if end_m <= start_m:
        return 0.0
    # frac 表示打卡时刻在窗口里走到了几成（0=刚开始，1=快结束），超出范围就钳住
    frac = (now_m - start_m) / (end_m - start_m)
    frac = max(0.0, min(1.0, frac))
    if slot == "morning":
        score = (1 - frac) * 10
    else:
        score = frac * 10
    return round(score, 1)


def effective_slot(conn, now=None):
    """真正决定「这次打卡算哪个时段」的函数，返回 (slot, window)。

    调试开关 checkin_debug_enabled=1 时：任何时间都允许打卡，slot 取 morning
    （演示和测试用，正式使用记得关）。否则按 current_slot 判断，不在窗口返回 (None, None)。
    """
    if now is None:
        now = datetime.now()
    windows = get_windows(conn)
    if db.get_setting(conn, "checkin_debug_enabled", "0") == "1":
        return "morning", windows["morning"]
    slot = current_slot(now, windows)
    if slot is None:
        return None, None
    return slot, windows[slot]
