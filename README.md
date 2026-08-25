# SMESLAB Web V1.0

本地 MES 学习系统，技术结构为：

- Python 3.13
- Flask
- python-oracledb
- Oracle 26ai Free / FREEPDB1
- SMESLAB 数据库用户

## 已实现功能

- 本地账号登录、退出和登录保护
- 首页数据库状态与数据数量概览
- PM_AREA 界区查询、新增、修改、删除
- 已关联装置的界区禁止改名、停用和删除
- PM_UNIT 装置查询、新增、修改、删除
- PM_MEASURE_POINT 测量点查询、新增、修改、停用和删除保护
- PM_POINT_DATA 仪表采集值录入、筛选、修正和删除
- 首页展示“界区 → 装置 → 测量点 → 采集值”业务链路
- 装置存在测量点时禁止删除，测量点存在采集值时禁止删除
- APP_OPERATION_LOG 记录业务操作及 Oracle 失败信息
- PM_INOUT_POINT 进出厂点主数据管理
- PM_INOUT_METER_REL 计量仪表有效期关系与重叠校验
- PM_SHIFT 班次管理与时间重叠保护
- PM_SHIFT_READING 期初/期末表底录入和班量自动计算
- 下一班次自动带入同一仪表的上一班期末表底
- 班量页面诊断状态无效、时间不匹配和缺少仪表关系
- 装置页面与启用界区下拉列表联动
- PM_UNIT_TR_NEW 真实参与 INSERT 和 UPDATE
- 安全复现并展示 ORA-01403 与 ORA-04088
- 故障实验自动回滚，不留下测试装置

## 启动方式

最简单的方式是双击项目目录中的 `start.bat`。

也可以在 PowerShell 中运行：

```powershell
cd C:\Users\guo\Documents\Codex\SMESLAB_WEB
.\.venv\Scripts\python.exe app.py
```

首次连接到新的 Oracle Free 数据库时，先按顺序准备数据库对象：

```powershell
.\.venv\Scripts\python.exe setup_phase1.py
.\.venv\Scripts\python.exe setup_phase2.py
.\.venv\Scripts\python.exe setup_phase3.py
.\.venv\Scripts\python.exe setup_phase4.py
```

浏览器访问：

```text
http://127.0.0.1:5000
```

## 本地配置

数据库和登录配置保存在 `.env` 中。该文件已经被 `.gitignore` 排除，
不要把其中的密码复制到代码、截图或公开仓库。

需要的配置项：

```text
DB_USER=SMESLAB
DB_PASSWORD="你的数据库密码"
DB_DSN=localhost:1521/FREEPDB1
FLASK_SECRET_KEY=随机密钥
APP_USERNAME=admin
APP_PASSWORD=本地登录密码
```

## 主要文件

```text
app.py                  Flask 路由和业务逻辑
db.py                   Oracle 连接
templates/              页面模板
static/style.css        页面样式
test_db.py              数据库连接检查
setup_phase2.py         第二阶段数据库对象检查与补齐（可重复执行）
setup_phase3.py         进出厂计量数据库对象检查与补齐（可重复执行）
setup_phase4.py         物料流转与报表数据库对象检查与补齐（可重复执行）
setup_phase1.py         基础业务表、序列和触发器初始化（可重复执行）
requirements.txt        Python 依赖清单
start.bat               Windows 快速启动
```

## 数据库对象

系统依赖以下对象：

```text
PM_AREA
PM_UNIT
PM_MEASURE_POINT
PM_POINT_DATA
APP_OPERATION_LOG
PM_INOUT_POINT
PM_INOUT_METER_REL
PM_SHIFT
PM_SHIFT_READING
PM_MATERIAL
PM_LINE
PM_TANK
PM_BUSINESS_RELATION
PM_DAILY_BALANCE
PM_MONTHLY_REPORT
PM_AREA_SEQ
PM_UNIT_SEQ
PM_MEASURE_POINT_SEQ
PM_POINT_DATA_SEQ
APP_OPERATION_LOG_SEQ
PM_INOUT_POINT_SEQ
PM_INOUT_METER_REL_SEQ
PM_SHIFT_SEQ
PM_SHIFT_READING_SEQ
PM_MATERIAL_SEQ
PM_LINE_SEQ
PM_TANK_SEQ
PM_BUSINESS_RELATION_SEQ
PM_DAILY_BALANCE_SEQ
PM_MONTHLY_REPORT_SEQ
PM_UNIT_TR_NEW
```

当前 `PM_UNIT_TR_NEW` 在装置 INSERT 或 UPDATE 前，根据 `AREA_NAME`
查询启用的 PM_AREA。找不到界区时，Oracle 会返回 ORA-01403 和 ORA-04088。
