# 校园点亮金牌打卡系统（Python 版）

学校晨读/晚读到位打卡：每个班级教室的大屏打开免登录班级链接，学生点自己的圆牌完成打卡（变金牌），教职工在后台看榜单、导入花名册。

这是学校 Java 项目 [campus-gold-checkin](https://github.com/tuyaosheng/campus-gold-checkin)（Spring Boot + MyBatis-Plus + MySQL）的 Python 重写版，用 FastAPI + SQLite 实现同一套核心业务规则：时间窗口、质量分、班内榜、唯一键防重复打卡。

## 运行方法

```bash
pip install -r requirements.txt
python3 main.py
# 打开 http://localhost:8099/?code=7A1B2C3D4E5F
```

- 演示班级：七年级1班特征码 `7A1B2C3D4E5F`，八年级2班特征码 `8B2C3D4E5F6A`（学生姓名全部虚构）。
- 默认不在打卡时间窗口内（早上 06:00-07:10、晚上 21:30-21:50）点圆牌会被拒绝。想随时演示，把数据库里 `sys_setting` 的 `checkin_debug_enabled` 改成 `1`（调试开关，与原系统一致），或直接运行测试看完整链路。
- 管理员账号 `admin` / `admin123`，仅演示用。正式部署必须改密码，并设置环境变量 `CHECKIN_SECRET`（token 签名密钥）和 `CHECKIN_DB`（数据库路径）。
- 跑测试：`python3 test_mvp.py`（用临时数据库，不污染正式库）。

## 接口一览

所有接口统一返回 `{code, message, data}`，业务错误用 code 区分（403 不在窗口、404 班级不存在、401 未登录），HTTP 本身返回 200，前端靠 code 判错——与原 Java 系统一致。

| 接口 | 说明 | 登录 |
|---|---|---|
| `GET /` | 打卡页 | 否 |
| `GET /api/public/roster?code=` | 班级信息 + 学生圆牌列表（序号、今日早晚状态） | 否 |
| `POST /api/public/check-in` | 打卡 `{code, student_id}`，重复打卡返回已打卡提示 | 否 |
| `POST /api/public/check-in/revoke` | 撤销打卡（同样受窗口限制） | 否 |
| `GET /api/public/leaderboard?code=` | 班内榜：次数降序 → 质量分总和降序 → 学号升序 | 否 |
| `POST /api/admin/login` | 管理员登录，返回 token（12 小时有效） | 否 |
| `POST /api/admin/import-students` | 花名册 CSV 导入（年级,班号,学号,姓名），班级不存在自动创建 | 是 |

## 与 Java 版的对应关系

| Java 版 | Python 版 |
|---|---|
| Controller | `main.py` 的 FastAPI 路由函数 |
| Service（CheckInServiceImpl 等） | `services.py` 业务函数 |
| MyBatis-Plus Mapper + Entity | `db.py` sqlite3 原生 SQL + 建表语句 |
| CheckInTimeUtil | `timeutil.py`（窗口判断、质量分、调试开关） |
| JwtAuthInterceptor + JwtUtil | `auth.py` 签名 token + `Depends(require_admin)` |
| GlobalExceptionHandler | `@app.exception_handler(BusinessError)` |
| EasyExcel 导入 | CSV 导入（第二版再做 Excel） |

重写时顺手修了 Java 版两个已知问题：密码从无盐 MD5 改为 pbkdf2 加盐哈希；建表脚本补上原 `init.sql` 缺失的 `student_info.display_order_no` 列。

## 业务规则（与原系统一致）

- 圆牌序号：`display_order_no` 有值用它，为空取学号末两位。
- 质量分 0-10 分，按打卡时刻在窗口内的位置线性计算：早上越早越高，晚上越晚越高。
- 同一学生同日同时段唯一（数据库唯一键），连点两次不会记两条。
- 撤销同样受时间窗口限制。

## 面试讲法

「我把学校的一个 Java 打卡系统用 FastAPI 重写了。核心链路是：特征码查班级、时间窗口校验、唯一键防重复、质量分按窗口位置线性计算、榜单按次数和质量分排序。登录用加盐哈希存密码、自制 HMAC 签名 token 并用依赖注入做拦截，顺手修了原系统无盐 MD5 和建表缺列两个问题。测试用注入假时间覆盖窗口外 403、重复打卡、撤销、导入去重等场景。」

## 后续计划（第二版）

Excel 导入导出、周榜月榜与段位规则、报表导出、四种角色的数据范围权限、SQLite 换 MySQL。
