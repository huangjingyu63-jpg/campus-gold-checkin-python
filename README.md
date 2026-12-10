# 校园点亮金牌打卡系统

学校晨读、晚读用的到位打卡系统。每个班教室的大屏打开自己班的链接，学生点自己的圆牌就完成打卡，圆牌变金色；老师在后台看榜单、导入花名册。

我用 FastAPI + SQLite 做的，前端是原生 HTML/CSS/JS。

## 怎么运行

```bash
pip install -r requirements.txt
python3 main.py
```

打开 http://localhost:8099/?code=7A1B2C3D4E5F 就能看到七年级1班的打卡页（演示数据，学生姓名是编的）。八年级2班的特征码是 `8B2C3D4E5F6A`。

打卡有时间窗口：早上 06:00-07:10、晚上 21:30-21:50，不在窗口内点圆牌会被拒绝。想随时演示的话，把数据库 `sys_setting` 表里的 `checkin_debug_enabled` 改成 1 就行。

管理员账号 `admin` / `admin123`（演示用）。跑测试：`python3 test_mvp.py`，用的是临时数据库，不会动正式数据。

## 业务规则

- 圆牌上的数字：学生有绑定序号就用序号，没有就取学号末两位。
- 质量分 0-10 分，按打卡时刻在窗口里的位置算：早上越早分越高，晚上越晚分越高（晚读卡着结束时间到，说明全程都在读）。
- 同一个学生同一天同一时段只能打一次，靠数据库唯一键保证，连点两次也不会记两条。
- 双击金牌可以撤销，撤销同样受时间窗口限制。
- 班内榜按打卡次数、质量分总和、学号排序。

## 接口

返回格式统一是 `{code, message, data}`，靠 code 区分错误（403 不在窗口、404 班级不存在、401 未登录）。

| 接口 | 说明 | 需要登录 |
|---|---|---|
| `GET /` | 打卡页 | 否 |
| `GET /api/public/roster?code=` | 班级信息和学生圆牌列表 | 否 |
| `POST /api/public/check-in` | 打卡 `{code, student_id}` | 否 |
| `POST /api/public/check-in/revoke` | 撤销打卡 | 否 |
| `GET /api/public/leaderboard?code=` | 班内榜 | 否 |
| `POST /api/admin/login` | 管理员登录，返回 token | 否 |
| `POST /api/admin/import-students` | 导入花名册 CSV（年级,班号,学号,姓名），班级不存在自动创建 | 是 |

## 代码结构

- `main.py`：路由和统一返回格式
- `services.py`：打卡、撤销、榜单、导入这些业务逻辑
- `timeutil.py`：时间窗口判断和质量分计算。时间是当参数传进来的，这样测试时能注入假时间，窗口外的场景也能测
- `db.py`：建表和数据库操作
- `auth.py`：登录。密码用加盐哈希存，token 用 HMAC 签名，12 小时有效
- `static/checkin.html`：打卡页面，单击打卡、双击撤销，每 5 秒刷新一次
- `test_mvp.py`：31 项测试，覆盖重复打卡、窗口外拒绝、撤销、导入去重这些场景

## 后续想做的

Excel 导入导出、周榜月榜、段位规则、不同角色看到的数据范围不一样、SQLite 换 MySQL。
