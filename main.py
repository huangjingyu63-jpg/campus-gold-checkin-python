# main.py —— 路由与装配：把 HTTP 请求接到 services 的业务函数上
# 对应 Java 版的三个 Controller（PublicApiController / AdminController）。
# 路由函数只做三件事：收参数 → 调业务函数 → 把结果包成 {code, message, data}。
import os
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, Header
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse

import auth
import db
import services
from services import BusinessError

app = FastAPI(title="校园点亮金牌打卡系统（Python 版）")

# 挂载静态文件目录（打卡页 checkin.html 在 static/ 下）
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# 启动时建表 + 写种子数据（重复调用安全）
db.init_db()


def now_provider():
    """统一取当前时间的入口。测试时可以把这个函数换成返回假时间，验证窗口外逻辑。"""
    return datetime.now()


# ---------- 统一返回格式 ----------
class ApiResponse(BaseModel):
    code: int
    message: str
    data: Any = None


def ok(data, message="请求成功"):
    return ApiResponse(code=200, message=message, data=data)


# 业务异常处理器：业务代码抛 BusinessError，这里统一包成 {code, message, data}。
# 业务错误也返回 HTTP 200，前端靠 body 里的 code 判错。
@app.exception_handler(BusinessError)
def handle_business_error(request: Request, exc: BusinessError):
    return JSONResponse(content={"code": exc.code, "message": exc.message, "data": None})


@app.exception_handler(Exception)
def handle_exception(request: Request, exc: Exception):
    return JSONResponse(content={"code": 500, "message": "服务器内部错误，请联系管理员", "data": None})


# ---------- 请求模型 ----------
class CheckInRequest(BaseModel):
    code: str          # 班级特征码
    student_id: int    # 学生 ID


class LoginRequest(BaseModel):
    username: str
    password: str


class ImportRequest(BaseModel):
    csv_text: str      # CSV 文本，每行：年级,班号,学号,姓名


# ---------- 登录校验依赖（对应 Java 版 JwtAuthInterceptor） ----------
def require_admin(authorization: str = Header(default="")):
    """请求进路由前先验 token：Authorization: Bearer <token>。

    token 无效抛 401 业务错误，路由函数根本不会被执行——这就是「拦截器」。
    """
    token = authorization[7:] if authorization.startswith("Bearer ") else ""
    username = auth.verify_token(token)
    if username is None:
        raise BusinessError(401, "未登录或登录已过期")
    return username


# ---------- 页面 ----------
@app.get("/")
def root():
    return FileResponse(os.path.join(STATIC_DIR, "checkin.html"))


# ---------- 公开接口（免登录，班级大屏用） ----------
@app.get("/api/public/roster")
def roster(code: str):
    """打卡页数据：班级信息 + 学生圆牌列表（含今日早晚状态）。"""
    conn = db.get_conn()
    try:
        return ok(services.get_roster(conn, code, now_provider()))
    finally:
        conn.close()


@app.post("/api/public/check-in")
def check_in(request: CheckInRequest):
    """单击圆牌打卡。窗口外返回 code 403，重复打卡返回已打卡提示。"""
    conn = db.get_conn()
    try:
        result = services.do_check_in(conn, request.code, request.student_id, now_provider())
        return ok(result, message=result["message"])
    finally:
        conn.close()


@app.post("/api/public/check-in/revoke")
def revoke(request: CheckInRequest):
    """双击金牌撤销打卡，同样受时间窗口限制。"""
    conn = db.get_conn()
    try:
        result = services.do_revoke(conn, request.code, request.student_id, now_provider())
        return ok(result, message=result["message"])
    finally:
        conn.close()


@app.get("/api/public/leaderboard")
def leaderboard(code: str):
    """班内战力榜：次数降序 → 质量分总和降序 → 学号升序。"""
    conn = db.get_conn()
    try:
        return ok(services.get_leaderboard(conn, code))
    finally:
        conn.close()


# ---------- 管理接口（需登录） ----------
@app.post("/api/admin/login")
def login(request: LoginRequest):
    """管理员登录：校验加盐哈希，成功返回 token。"""
    conn = db.get_conn()
    try:
        user = conn.execute(
            "SELECT * FROM sys_user WHERE username = ?", (request.username,)
        ).fetchone()
        if user is None or not auth.verify_password(request.password, user["password_hash"], user["salt"]):
            raise BusinessError(401, "账号或密码错误")
        return ok({"token": auth.create_token(user["username"]), "username": user["username"]}, message="登录成功")
    finally:
        conn.close()


@app.post("/api/admin/import-students")
def import_students(request: ImportRequest, username: str = Depends(require_admin)):
    """花名册 CSV 导入（需 token）。班级不存在自动创建，学生按班级+学号去重。"""
    conn = db.get_conn()
    try:
        return ok(services.import_students(conn, request.csv_text), message="导入完成")
    finally:
        conn.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8099)  # 端口与原 Java 版一致
