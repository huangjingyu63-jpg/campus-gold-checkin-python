# services.py —— 业务函数层：打卡、撤销、榜单、导入的真正逻辑
# 对应 Java 版的 CheckInServiceImpl / AdminServiceImpl。
# 路由函数（main.py）只收参数、调这里的函数、把结果包成 {code, message, data} 返回。
import csv
import io
import secrets
import sqlite3
from datetime import datetime

import timeutil


class BusinessError(Exception):
    """业务错误：带一个业务码和中文提示。main.py 的异常处理器会把它包成 {code, message, data}。

    例：raise BusinessError(403, "不在打卡时间窗口内") → 前端收到 {"code": 403, ...}。
    """

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def get_class_by_code(conn, code):
    """按特征码查班级，查不到抛 404 业务错误。"""
    row = conn.execute("SELECT * FROM class_info WHERE unique_code = ?", (code,)).fetchone()
    if row is None:
        raise BusinessError(404, "班级特征码不存在")
    return row


def display_no(student):
    """圆牌显示序号：display_order_no 有值就用它，为空取学号的末两位。

    例：学号 20270105 → '05'；学号只有 1 位数字就取该位（与原系统规则一致）。
    """
    if student["display_order_no"] is not None:
        return str(student["display_order_no"])
    digits = "".join(ch for ch in student["student_no"] if ch.isdigit())
    if len(digits) >= 2:
        return digits[-2:]
    return digits or student["student_no"]


def _today_records(conn, class_id, today):
    """查某班今天的全部打卡记录，整理成 {(student_id, slot): 记录} 方便逐个学生查状态。"""
    rows = conn.execute(
        "SELECT * FROM check_in_record WHERE class_id = ? AND check_date = ?",
        (class_id, today),
    ).fetchall()
    return {(row["student_id"], row["slot"]): row for row in rows}


def get_roster(conn, code, now=None):
    """打卡页数据：班级信息 + 学生列表（序号、今日早晚打卡状态与时间）。

    数据流：特征码 → 查班级 → 查学生 → 查今日记录 → 逐个拼状态。
    """
    if now is None:
        now = datetime.now()
    class_row = get_class_by_code(conn, code)
    today = now.strftime("%Y-%m-%d")
    records = _today_records(conn, class_row["id"], today)

    students = conn.execute(
        "SELECT * FROM student_info WHERE class_id = ?", (class_row["id"],)
    ).fetchall()

    student_list = []
    for stu in students:
        morning = records.get((stu["id"], "morning"))
        evening = records.get((stu["id"], "evening"))
        student_list.append({
            "student_id": stu["id"],
            "student_no": stu["student_no"],
            "student_name": stu["student_name"],
            "display_no": display_no(stu),
            "morning": {"checked": morning is not None, "time": morning["check_time"][:5] if morning else None},
            "evening": {"checked": evening is not None, "time": evening["check_time"][:5] if evening else None},
        })
    # 按圆牌序号数字排序，序号相同再按学号
    student_list.sort(key=lambda s: (int(s["display_no"]) if s["display_no"].isdigit() else 999, s["student_no"]))

    slot, _ = timeutil.effective_slot(conn, now)
    return {
        "class": {
            "id": class_row["id"],
            "grade_name": class_row["grade_name"],
            "class_name": class_row["class_name"],
            "teacher_name": class_row["teacher_name"],
        },
        "students": student_list,
        "current_slot": slot,
        "debug": slot is not None and timeutil.current_slot(now, timeutil.get_windows(conn)) is None,
    }


def _get_student_in_class(conn, class_id, student_id):
    """查学生并确认他属于这个班，不属于抛 404。"""
    row = conn.execute(
        "SELECT * FROM student_info WHERE id = ? AND class_id = ?", (student_id, class_id)
    ).fetchone()
    if row is None:
        raise BusinessError(404, "该学生不在这个班级")
    return row


def do_check_in(conn, code, student_id, now=None):
    """打卡：查班级学生 → 判时间窗口 → 插一条记录 → 返回时间和质量分。

    重复打卡时唯一键会拦住插入，这里捕获后返回「已打卡」提示（不报错、不重复记）。
    """
    if now is None:
        now = datetime.now()
    class_row = get_class_by_code(conn, code)
    student = _get_student_in_class(conn, class_row["id"], student_id)

    slot, window = timeutil.effective_slot(conn, now)
    if slot is None:
        raise BusinessError(403, "不在打卡时间窗口内")

    today = now.strftime("%Y-%m-%d")
    check_time = now.strftime("%H:%M:%S")
    score = timeutil.quality_score(slot, now, window)
    try:
        conn.execute(
            "INSERT INTO check_in_record(student_id, class_id, check_date, slot, check_time, quality_score) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (student["id"], class_row["id"], today, slot, check_time, score),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        # 唯一键冲突 = 今天这个时段已经打过了。查出原记录，把原时间告诉前端。
        conn.rollback()
        old = conn.execute(
            "SELECT * FROM check_in_record WHERE student_id = ? AND check_date = ? AND slot = ?",
            (student["id"], today, slot),
        ).fetchone()
        return {
            "student_id": student["id"],
            "slot": slot,
            "check_time": old["check_time"][:5],
            "quality_score": old["quality_score"],
            "already": True,
            "message": "已打卡，请勿重复点击",
        }
    return {
        "student_id": student["id"],
        "slot": slot,
        "check_time": check_time[:5],
        "quality_score": score,
        "already": False,
        "message": "打卡成功",
    }


def do_revoke(conn, code, student_id, now=None):
    """撤销打卡：同样受时间窗口限制（和原系统一致，双击已点亮的金牌触发）。"""
    if now is None:
        now = datetime.now()
    class_row = get_class_by_code(conn, code)
    student = _get_student_in_class(conn, class_row["id"], student_id)

    slot, _ = timeutil.effective_slot(conn, now)
    if slot is None:
        raise BusinessError(403, "不在打卡时间窗口内，不能撤销")

    today = now.strftime("%Y-%m-%d")
    cur = conn.execute(
        "DELETE FROM check_in_record WHERE student_id = ? AND check_date = ? AND slot = ?",
        (student["id"], today, slot),
    )
    conn.commit()
    if cur.rowcount == 0:
        return {"student_id": student["id"], "slot": slot, "message": "尚未打卡，无需撤销"}
    return {"student_id": student["id"], "slot": slot, "message": "撤销成功"}


def get_leaderboard(conn, code):
    """班内榜：累计打卡次数降序 → 质量分总和降序 → 学号升序（与原系统排序一致）。

    LEFT JOIN 保证没打过卡的学生也出现在榜上（次数 0），榜单才是全班的。
    """
    class_row = get_class_by_code(conn, code)
    rows = conn.execute(
        """
        SELECT s.id AS student_id, s.student_no, s.student_name,
               COUNT(r.id) AS check_count,
               COALESCE(SUM(r.quality_score), 0) AS quality_total
        FROM student_info s
        LEFT JOIN check_in_record r ON r.student_id = s.id
        WHERE s.class_id = ?
        GROUP BY s.id
        ORDER BY check_count DESC, quality_total DESC, s.student_no ASC
        """,
        (class_row["id"],),
    ).fetchall()
    return [
        {
            "rank": i + 1,
            "student_id": row["student_id"],
            "student_no": row["student_no"],
            "student_name": row["student_name"],
            "check_count": row["check_count"],
            "quality_total": round(row["quality_total"], 1),
        }
        for i, row in enumerate(rows)
    ]


def import_students(conn, csv_text):
    """花名册 CSV 导入。每行四列：年级,班号,学号,姓名（第一行可以是表头）。

    规则（与原系统一致）：班号自动补「班」字；班级不存在自动创建并生成
    12 位大写十六进制特征码；学生按（班级+学号）匹配，已存在就更新姓名。
    返回成功/失败行数和失败原因，失败的行不影响其他行导入。
    """
    reader = csv.reader(io.StringIO(csv_text.strip()))
    success = 0
    failures = []
    created_classes = []

    for line_no, row in enumerate(reader, start=1):
        cells = [c.strip() for c in row]
        if not cells or all(c == "" for c in cells):
            continue
        if cells[0] == "年级":  # 表头行跳过
            continue
        if len(cells) < 4:
            failures.append({"line": line_no, "reason": "列数不足，需要 年级,班号,学号,姓名 四列"})
            continue
        grade_name, class_name, student_no, student_name = cells[0], cells[1], cells[2], cells[3]
        if not student_no or not student_name:
            failures.append({"line": line_no, "reason": "学号或姓名为空"})
            continue
        if not class_name.endswith("班"):
            class_name = class_name + "班"

        # 查班级，没有就创建（特征码 12 位大写十六进制）
        class_row = conn.execute(
            "SELECT * FROM class_info WHERE grade_name = ? AND class_name = ?",
            (grade_name, class_name),
        ).fetchone()
        if class_row is None:
            unique_code = secrets.token_hex(6).upper()
            cur = conn.execute(
                "INSERT INTO class_info(grade_name, class_name, unique_code) VALUES (?, ?, ?)",
                (grade_name, class_name, unique_code),
            )
            class_id = cur.lastrowid
            created_classes.append({"grade_name": grade_name, "class_name": class_name, "unique_code": unique_code})
        else:
            class_id = class_row["id"]

        # 按（班级+学号）去重：已存在更新姓名，不存在插入
        existing = conn.execute(
            "SELECT id FROM student_info WHERE class_id = ? AND student_no = ?",
            (class_id, student_no),
        ).fetchone()
        if existing:
            conn.execute("UPDATE student_info SET student_name = ? WHERE id = ?", (student_name, existing["id"]))
        else:
            conn.execute(
                "INSERT INTO student_info(class_id, student_no, student_name) VALUES (?, ?, ?)",
                (class_id, student_no, student_name),
            )
        success += 1

    conn.commit()
    return {"success": success, "failed": len(failures), "failures": failures, "created_classes": created_classes}
