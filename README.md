# 蒲尾河务·漂浮物打捞派船

基础设施 / 数据库 · GiST 空间近邻与候选并列裁决 · 小型纯后端服务

蒲尾河务 14 人打捞班接收巡河员标注的拦污浮标和漂浮物堆积。巡河员会补报哪片水域何时封航：试派按打捞点上报时刻查当时生效的封航，船到打捞点的直线只要碰到封航水域就排除（擦边也算），其余船照原规则补足候选。班长在同一调度批次为各点选船，下游船组接收派单和剩余航程。用纸图量距离会漏掉吃水限制、把同一艘船派给两个点，并在等距时漏掉剩余航程较长的船。

## 模块

1. 航区事件清单
2. 打捞船状态
3. 封航水域版本
4. 空间近邻试派
5. 派船与待办证据

## 核心机制

在 PostgreSQL 临时船位表上建设 point GiST。SQL 先按航区、净载、吃水和航程筛选，再由 <-> 做 KNN 检索并保留边界并列。Python 用整数几何剔除封航水域、用整数距离平方、剩余航程和船号裁决，按紧急度和上报时间占用船位。

封航规则是带时间窗的矩形水域（`closed_from_minute` 含、`reopened_at_minute` 不含），每次补报追加一个不可变版本，编号递增。一批试派在提交时钉住当前版本，整批都用这一份；执行时按每个打捞点自己的上报时刻取生效封航。

封航规则更新后，旧结果失效的条件是：原本未分配时合格的船对某个打捞点的通行判定变了。判定只在“试派前合格”的船上比较，且只比直线通行这一项；与打捞点无关的补报不会让结果失效，把封航恢复到原先状态也会让结果重新有效。失效结果不能当作当前结果回读（详情与导出都会重新对照最新版本，导出返回 409），历史回读（`/api/runs/{id}/closure`）仍能查到当时钉住的那份封航记录。补报与试派在同一把串行化锁下提交，不会出现“更正已提交但旧结果仍被当作当前结果”的交错。

使用米制平面坐标、矩形封航水域和直线往返航程，适用于巡检图上的近岸预派，不计算实际航道、水流和靠泊时间。

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18472`。直接后端端口为 `19472`，数据库端口为 `17972`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行和运行证据 |
| db | PostgreSQL 16 / 输入、任务、证据和审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18472/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. 巡河员补报封航时 POST `/api/closures`，提交 `{"closures":[ ... ]}`；返回新版本编号与因此失效的试派 ID。
5. POST `/api/batches` 保存这次交班快照，请求示例如下。
6. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行；该任务钉住提交时的封航版本。
7. GET `/api/runs/{id}` 直到状态为 `succeeded`，检查证据与 `stale` 标记；`GET /api/runs/{id}/closure` 可回读该任务钉住的封航记录。
8. GET `/api/runs/{id}/export` 下载 JSON；若结果已被更新的封航规则判为失效则返回 409。管理员可以从 `/api/audit` 查到创建、封航、排队和完成记录。

```json
{
  "label": "交班验证",
  "data": {
    "nearest_limit": 1,
    "clearance_cm": 15,
    "vessels": [
      {
        "vessel_id": "SKIM-01",
        "zone": "NORTH",
        "x_m": 40,
        "y_m": 30,
        "status": "available",
        "capacity_kg": 250,
        "draft_cm": 38,
        "travel_budget_m": 240
      },
      {
        "vessel_id": "SKIM-02",
        "zone": "NORTH",
        "x_m": -30,
        "y_m": 40,
        "status": "available",
        "capacity_kg": 240,
        "draft_cm": 40,
        "travel_budget_m": 300
      },
      {
        "vessel_id": "SKIM-03",
        "zone": "NORTH",
        "x_m": 0,
        "y_m": 1,
        "status": "available",
        "capacity_kg": 160,
        "draft_cm": 25,
        "travel_budget_m": 400
      },
      {
        "vessel_id": "SKIM-04",
        "zone": "NORTH",
        "x_m": 10,
        "y_m": 0,
        "status": "available",
        "capacity_kg": 600,
        "draft_cm": 58,
        "travel_budget_m": 400
      },
      {
        "vessel_id": "SKIM-05",
        "zone": "SOUTH",
        "x_m": 3,
        "y_m": 0,
        "status": "available",
        "capacity_kg": 260,
        "draft_cm": 30,
        "travel_budget_m": 400
      },
      {
        "vessel_id": "SKIM-06",
        "zone": "NORTH",
        "x_m": 6,
        "y_m": 8,
        "status": "available",
        "capacity_kg": 260,
        "draft_cm": 30,
        "travel_budget_m": 15
      },
      {
        "vessel_id": "SKIM-07",
        "zone": "NORTH",
        "x_m": 5,
        "y_m": 0,
        "status": "maintenance",
        "capacity_kg": 300,
        "draft_cm": 30,
        "travel_budget_m": 400
      }
    ],
    "pickups": [
      {
        "pickup_id": "NET-12",
        "zone": "NORTH",
        "x_m": 5,
        "y_m": 0,
        "urgency": 2,
        "reported_minute": 420,
        "load_kg": 220,
        "depth_cm": 70
      },
      {
        "pickup_id": "BOOM-07",
        "zone": "NORTH",
        "x_m": 0,
        "y_m": 0,
        "urgency": 5,
        "reported_minute": 450,
        "load_kg": 220,
        "depth_cm": 65
      },
      {
        "pickup_id": "REED-83",
        "zone": "NORTH",
        "x_m": 0,
        "y_m": 0,
        "urgency": 2,
        "reported_minute": 433,
        "load_kg": 300,
        "depth_cm": 64
      }
    ]
  }
}
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现；`closures.py` 与 `geometry.py` 是封航判定与整数几何。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取；`routes/closures.py`、`repositories/versions.py` 负责封航版本。
- `backend/src/models.py` 定义用户、批次、封航版本、任务、运行证据与审计表。`runs` 钉住 `closure_version_id`，`stale`/`superseded_by`/`checked_revision` 记录失效判定。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT 与 seed 配置。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

封航补报示例（POST `/api/closures`）：

```json
{
  "closures": [
    {
      "closure_id": "FW-26",
      "zone": "NORTH",
      "x_min_m": 0,
      "y_min_m": 0,
      "x_max_m": 5,
      "y_max_m": 1,
      "closed_from_minute": 400,
      "reopened_at_minute": 440
    }
  ]
}
```

## 许可证

本批项目使用 MIT License，见 LICENSE。
