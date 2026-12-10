# test_mvp.py —— MVP 自动化测试：用 TestClient + 临时数据库跑完整条打卡链
# 运行：python3 test_mvp.py（需要 fastapi + httpx，见 requirements.txt 说明）
# 思路和汉字谜盒的验证一样：不启动真服务器，直接在进程里发请求，
# 时间靠注入假 now 控制，不用真的等到早上六点。
import os
import tempfile
from datetime import datetime

# 必须在 import main 之前把数据库指到临时文件，避免污染正式 checkin.db
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["CHECKIN_DB"] = _tmp.name

import db
import main
import timeutil
from fastapi.testclient import TestClient

client = TestClient(main.app, raise_server_exceptions=False)

passed = 0
total = 0


def check(name, cond):
    global passed, total
    total += 1
    print(("PASS " if cond else "FAIL ") + name)
    passed += bool(cond)


CODE1 = db.CLASS1_CODE

# ---------- 1. roster 正常 ----------
r = client.get("/api/public/roster", params={"code": CODE1}).json()
check("roster 返回 200", r["code"] == 200)
check("roster 班级是七年级1班", r["data"]["class"]["grade_name"] == "七年级" and r["data"]["class"]["class_name"] == "1班")
check("roster 有 8 名学生", len(r["data"]["students"]) == 8)
stu5 = [s for s in r["data"]["students"] if s["student_no"] == "20270105"][0]
check("display_no 为空时取学号末两位(05)", stu5["display_no"] == "05")
r = client.get("/api/public/roster", params={"code": "WRONGCODE123"}).json()
check("特征码错误返回 404 业务码", r["code"] == 404)

# ---------- 2. 时间工具单元检查 ----------
w = {"morning": ("06:00", "07:10"), "evening": ("21:30", "21:50")}
check("06:30 判定为 morning", timeutil.current_slot(datetime(2026, 1, 1, 6, 30), w) == "morning")
check("21:40 判定为 evening", timeutil.current_slot(datetime(2026, 1, 1, 21, 40), w) == "evening")
check("12:00 判定为不在窗口", timeutil.current_slot(datetime(2026, 1, 1, 12, 0), w) is None)
check("早上窗口起点质量分 10", timeutil.quality_score("morning", datetime(2026, 1, 1, 6, 0), w["morning"]) == 10.0)
check("早上窗口终点质量分 0", timeutil.quality_score("morning", datetime(2026, 1, 1, 7, 10), w["morning"]) == 0.0)
check("晚上窗口终点质量分 10（越晚越高）", timeutil.quality_score("evening", datetime(2026, 1, 1, 21, 50), w["evening"]) == 10.0)

# ---------- 3. 调试开关开时打卡成功 / 重复被拦 / 撤销 ----------
conn = db.get_conn()
db.set_setting(conn, "checkin_debug_enabled", "1")
conn.close()

r = client.get("/api/public/roster", params={"code": CODE1}).json()
sid = r["data"]["students"][0]["student_id"]

r = client.post("/api/public/check-in", json={"code": CODE1, "student_id": sid}).json()
check("调试开时打卡成功", r["code"] == 200 and r["data"]["already"] is False)

r = client.post("/api/public/check-in", json={"code": CODE1, "student_id": sid}).json()
check("重复打卡返回已打卡提示", r["code"] == 200 and r["data"]["already"] is True and "已打卡" in r["message"])
conn = db.get_conn()
count = conn.execute("SELECT COUNT(*) FROM check_in_record WHERE student_id = ?", (sid,)).fetchone()[0]
conn.close()
check("重复打卡后记录仍只有 1 条（唯一键生效）", count == 1)

r = client.post("/api/public/check-in/revoke", json={"code": CODE1, "student_id": sid}).json()
check("撤销成功", r["code"] == 200 and "撤销成功" in r["message"])
r = client.get("/api/public/roster", params={"code": CODE1}).json()
me = [s for s in r["data"]["students"] if s["student_id"] == sid][0]
check("撤销后 roster 显示未打卡", me["morning"]["checked"] is False)

# ---------- 4. 窗口外且调试关时 403 ----------
conn = db.get_conn()
db.set_setting(conn, "checkin_debug_enabled", "0")
conn.close()
main.now_provider = lambda: datetime(2026, 1, 1, 12, 0)  # 注入假时间：中午 12 点，不在任何窗口
r = client.post("/api/public/check-in", json={"code": CODE1, "student_id": sid}).json()
check("窗口外打卡返回 403 业务码", r["code"] == 403)
r = client.post("/api/public/check-in/revoke", json={"code": CODE1, "student_id": sid}).json()
check("窗口外撤销也返回 403", r["code"] == 403)
main.now_provider = lambda: datetime(2026, 1, 1, 6, 30)  # 注入假时间：早上窗口内

# ---------- 5. 榜单排序 ----------
r = client.get("/api/public/roster", params={"code": CODE1}).json()
students = r["data"]["students"]
first_id, second_id = students[0]["student_id"], students[1]["student_id"]
client.post("/api/public/check-in", json={"code": CODE1, "student_id": first_id})
client.post("/api/public/check-in", json={"code": CODE1, "student_id": second_id})
# 直接往库里给 second 补一条昨天的记录，让他的累计次数=2、first=1，验证次数降序
conn = db.get_conn()
class_id = conn.execute("SELECT id FROM class_info WHERE unique_code = ?", (CODE1,)).fetchone()[0]
conn.execute(
    "INSERT INTO check_in_record(student_id, class_id, check_date, slot, check_time, quality_score) "
    "VALUES (?, ?, '2025-12-31', 'morning', '06:05:00', 9.0)",
    (second_id, class_id),
)
conn.commit()
conn.close()
r = client.get("/api/public/leaderboard", params={"code": CODE1}).json()
board = r["data"]
check("榜单返回 200 且 8 人全在榜", r["code"] == 200 and len(board) == 8)
check("次数多的人排第一", board[0]["student_id"] == second_id and board[0]["check_count"] == 2)
check("次数 1 的人排第二", board[1]["student_id"] == first_id and board[1]["check_count"] == 1)
check("没打卡的人在榜尾且次数 0", board[-1]["check_count"] == 0)

# ---------- 6. 登录与导入 ----------
r = client.post("/api/admin/login", json={"username": "admin", "password": "wrong-pass"}).json()
check("错误密码被拒（401）", r["code"] == 401)
r = client.post("/api/admin/login", json={"username": "admin", "password": "admin123"}).json()
check("正确密码登录成功并拿到 token", r["code"] == 200 and bool(r["data"]["token"]))
token = r["data"]["token"]

csv_text = "年级,班号,学号,姓名\n九年级,3,20290301,赵小鹏\n九年级,3,20290302,钱小琳\n九年级,3,,缺学号的人\n"
r = client.post("/api/admin/import-students", json={"csv_text": csv_text}).json()
check("不带 token 导入被拒（401）", r["code"] == 401)
r = client.post(
    "/api/admin/import-students",
    json={"csv_text": csv_text},
    headers={"Authorization": f"Bearer {token}"},
).json()
check("导入成功 2 行失败 1 行", r["code"] == 200 and r["data"]["success"] == 2 and r["data"]["failed"] == 1)
check("新班级九年级3班自动创建", len(r["data"]["created_classes"]) == 1 and r["data"]["created_classes"][0]["class_name"] == "3班")
new_code = r["data"]["created_classes"][0]["unique_code"]
check("新班级特征码是 12 位大写十六进制", len(new_code) == 12 and all(c in "0123456789ABCDEF" for c in new_code))
r = client.get("/api/public/roster", params={"code": new_code}).json()
names = [s["student_name"] for s in r["data"]["students"]]
check("导入后 roster 能查到新学生", "赵小鹏" in names and "钱小琳" in names)

# 重复导入同一学生：按班级+学号去重更新，不重复建人
r = client.post(
    "/api/admin/import-students",
    json={"csv_text": "九年级,3,20290301,赵小鹏改名\n"},
    headers={"Authorization": f"Bearer {token}"},
).json()
r2 = client.get("/api/public/roster", params={"code": new_code}).json()
check("重复导入去重更新姓名", r["data"]["success"] == 1 and len(r2["data"]["students"]) == 2
      and any(s["student_name"] == "赵小鹏改名" for s in r2["data"]["students"]))

# ---------- 7. 首页 ----------
r = client.get("/")
check("首页返回打卡页", r.status_code == 200 and "点亮金牌" in r.text)

print(f"\nTOTAL {passed}/{total} passed")
raise SystemExit(0 if passed == total else 1)
