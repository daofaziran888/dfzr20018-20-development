# 中药材种植溯源管理平台

种植户、质检员和采购商协作管理中药材从种源选育、田间管理、采收加工到流通溯源的全链条数据，确保每批药材可追溯至具体地块与农事操作。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

核对表工作台：<http://127.0.0.1:5173/yield_reconciliation>（可导出核对表、按快照重新取得，
并按采收编号发起更正）。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 种源管理 | `seed_source` | 种源档案 | 品种名称、种源产地、供应单位 |
| 地块台账 | `plot` | 种植地块 | 地块编号、面积亩数、土壤类型 |
| 农事记录 | `cultivation` | 农事台账 | 操作类型、操作日期、使用农资 |
| 农药施用 | `pesticide` | 施药记录 | 农药名称、稀释倍数、施用面积 |
| 施肥管理 | `fertilizer` | 施肥记录 | 肥料名称、施用量、施用方式 |
| 灌溉排涝 | `irrigation` | 灌溉记录 | 灌溉方式、用水量、灌溉时段 |
| 生长观测 | `growth` | 观测记录 | 观测日期、株高厘米、叶片数 |
| 采收记录 | `harvest` | 采收批次 | 采收日期、采收部位、鲜重公斤 |
| 产地加工 | `processing` | 加工记录 | 加工方法、加工日期、成品名称 |
| 质量检测 | `quality_test` | 检测报告 | 检测项目、检测标准、检测结果 |
| 仓储管理 | `warehouse` | 入库记录 | 批次编号、入库数量、仓储条件 |
| 溯源码 | `trace_code` | 溯源码 | 溯源码号、关联批次、生成日期 |
| 认证管理 | `certification` | 认证档案 | 认证类型、认证机构、发证日期 |
| 采购订单 | `purchase` | 订单 | 采购商、药材品种、订购数量 |
| 出库发运 | `shipment` | 发运单 | 发运批次、承运单位、发运日期 |
| 退货处理 | `return_order` | 退货单 | 退货原因、退货数量、申请日期 |
| 行情监测 | `price_trend` | 行情数据 | 药材品种、市场报价、报价日期 |
| 产量年报 | `annual_output` | 年报统计 | 统计年度、总产量公斤、平均亩产 |
| 产量差异核对表 | `yield_reconciliation` | 核对表 | 统计年度、核对表编号、关联采收批次、采用公斤合计 |
| 称重更正单 | `weight_correction` | 更正单 | 更正单号、原称重公斤、更正公斤、是否本轮采用、补刊编号 |
| 产量补刊 | `yield_supplement` | 补刊 | 补刊编号、关联更正单、原单号、结算公斤 |

### 产量差异核对与更正

年报确认按**实际采收日**归属统计年度，跨年登记批次仍回到实际采收年度；
核对表逐批列示 `原称重公斤`、`已核准更正公斤`、`本轮采用公斤`，可回算。

```text
GET  /api/yield_reconciliation/export?统计年度=2026          # 导出并返回 X-Export-Snapshot
GET  /api/yield_reconciliation/export?snapshot=...&download=false  # 重新取得同一次内容
GET  /api/harvest/weights?year=2026                         # 逐批称重依据
GET  /api/harvest/{采收编号}/correction                     # 原称重、更正单、补刊轨迹
POST /api/harvest/{采收编号}/correction                     # 指认原称重提交更正（重复投递返回原单）
GET  /api/annual_output/statement?year=2026                 # 正式轮对账：本轮采用 20 还是 22
GET  /api/annual_output/{id}/statement                      # 按某条年报对账
GET  /api/yield_reconciliation/{id}/detail                  # 核对表逐批明细
```

状态流转：

- 采收记录提交更正 → 生成独立 `CORR-{年度}-{序号}` 更正单（`待审定`）；
- 年报确认仍在进行（存在 `待确认` 年报轮次）时核准 → `是否本轮采用=是`，本轮按 `原称重 + 更正` 计算；
- 正式轮已办结后核准 → `是否本轮采用=否`，按原更正单生成补刊 `SUPP-{年度}-{序号}` 结算差额；
- 未核准的迟报批次（`待确认`）本轮不采用，保留 `未采信原因` 与 `后续办理`。


## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
