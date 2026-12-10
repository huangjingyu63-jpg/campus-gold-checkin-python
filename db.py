# db.py —— 数据库层：建表、种子数据、连接
# 对应 Java 版的 Entity（5 张表）+ MyBatis-Plus Mapper。
# 这里不用 ORM，直接用标准库 sqlite3 写原生 SQL，每条查询都看得见。
import os
import sqlite3

import auth

# 数据库文件路径：环境变量 CHECKIN_DB 可覆盖（测试时指向临时文件）
DB_PATH = os.environ.get("CHECKIN_DB", os.path.join(os.path.dirname(__file__), "checkin.db"))

# 种子班级的特征码（12 位大写十六进制，和原系统生成规则一致）
CLASS1_CODE = "7A1B2C3D4E5F"   # 七年级1班
CLASS2_CODE = "8B2C3D4E5F6A"   # 八年级2班


def get_conn():
    """每次操作开一个新连接，用完关闭。row_factory 让查询结果能用列名取值。"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """建表 + 写入种子数据。重复调用安全：表用 IF NOT EXISTS，种子只在空表时写。"""
    conn = get_conn()
    cur = conn.cursor()

    # 班级表：unique_code 是免登录打卡链接里的特征码，一个班一个
    cur.execute("""
        CREATE TABLE IF NOT EXISTS class_info (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            grade_name TEXT NOT NULL,
            class_name TEXT NOT NULL,
            unique_code TEXT NOT NULL UNIQUE,
            teacher_name TEXT DEFAULT ''
        )
    """)

    # 学生表：display_order_no 是圆牌显示序号，可空（空时取学号末两位）
    cur.execute("""
        CREATE TABLE IF NOT EXISTS student_info (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL REFERENCES class_info(id),
            student_no TEXT NOT NULL,
            student_name TEXT NOT NULL,
            display_order_no INTEGER
        )
    """)

    # 打卡记录表：唯一键 (student_id, check_date, slot) 保证同一学生同日同时段只能打一次
    # slot 取值 'morning'（早）/ 'evening'（晚）
    cur.execute("""
        CREATE TABLE IF NOT EXISTS check_in_record (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL REFERENCES student_info(id),
            class_id INTEGER NOT NULL REFERENCES class_info(id),
            check_date TEXT NOT NULL,
            slot TEXT NOT NULL,
            check_time TEXT NOT NULL,
            quality_score REAL NOT NULL,
            UNIQUE(student_id, check_date, slot)
        )
    """)

    # 后台用户表：密码只存加盐哈希，绝不存明文（Java 版是无盐 MD5，这里顺手修掉）
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sys_user (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'ADMIN'
        )
    """)

    # 系统设置表：时间窗口、调试开关等键值对
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sys_setting (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    # 默认设置：早上 06:00-07:10，晚上 21:30-21:50（与原系统默认一致），调试开关默认关
    default_settings = {
        "morning_start": "06:00",
        "morning_end": "07:10",
        "evening_start": "21:30",
        "evening_end": "21:50",
        "checkin_debug_enabled": "0",
    }
    for key, value in default_settings.items():
        cur.execute("INSERT OR IGNORE INTO sys_setting(key, value) VALUES (?, ?)", (key, value))

    # 种子数据只在班级表为空时写入。姓名全部虚构，不用任何真实学生数据。
    cur.execute("SELECT COUNT(*) FROM class_info")
    if cur.fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO class_info(grade_name, class_name, unique_code, teacher_name) VALUES (?, ?, ?, ?)",
            ("七年级", "1班", CLASS1_CODE, "王老师"),
        )
        class1_id = cur.lastrowid
        cur.execute(
            "INSERT INTO class_info(grade_name, class_name, unique_code, teacher_name) VALUES (?, ?, ?, ?)",
            ("八年级", "2班", CLASS2_CODE, "李老师"),
        )
        class2_id = cur.lastrowid

        # 每班 8 名虚构学生。学号形如 20270101，末两位是 01..08。
        # 前 4 名给 display_order_no，后 4 名留空，用来演示「取学号末两位」的兜底规则。
        names1 = ["林小满", "陈一诺", "周子航", "吴佳怡", "郑浩然", "孙雨桐", "何俊杰", "罗思远"]
        names2 = ["徐子墨", "马欣怡", "朱天宇", "胡可欣", "郭子睿", "何雨泽", "高雅婷", "梁俊熙"]
        for i, name in enumerate(names1):
            order_no = i + 1 if i < 4 else None
            cur.execute(
                "INSERT INTO student_info(class_id, student_no, student_name, display_order_no) VALUES (?, ?, ?, ?)",
                (class1_id, f"202701{ i + 1:02d}", name, order_no),
            )
        for i, name in enumerate(names2):
            order_no = i + 1 if i < 4 else None
            cur.execute(
                "INSERT INTO student_info(class_id, student_no, student_name, display_order_no) VALUES (?, ?, ?, ?)",
                (class2_id, f"202802{ i + 1:02d}", name, order_no),
            )

    # 默认管理员 admin / admin123（仅演示，正式使用必须改密码并设置 CHECKIN_SECRET）
    cur.execute("SELECT COUNT(*) FROM sys_user WHERE username = 'admin'")
    if cur.fetchone()[0] == 0:
        password_hash, salt = auth.hash_password("admin123")
        cur.execute(
            "INSERT INTO sys_user(username, password_hash, salt, role) VALUES (?, ?, ?, 'ADMIN')",
            ("admin", password_hash, salt),
        )

    conn.commit()
    conn.close()


def get_setting(conn, key, default=""):
    """读一个系统设置，读不到返回 default。"""
    row = conn.execute("SELECT value FROM sys_setting WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    """写一个系统设置（有则更新，无则插入）。"""
    conn.execute(
        "INSERT INTO sys_setting(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    conn.commit()
