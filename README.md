# 古树名木保护管理系统

古树保护工程师、巡护技师和养护专员共同管理古树名木保护信息，记录生长监测数据，制定养护方案后按规程编制保护档案。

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

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 古树登记 | `tree_register` | 古树档案 | 古树编号、树种名称、树龄估算 |
| 生长监测 | `growth_monitor` | 监测记录 | 监测编号、古树编号、新梢长度 |
| 土壤检测 | `soil_test` | 检测记录 | 检测编号、古树编号、有机质含量 |
| 养护方案 | `conserve_plan` | 养护方案 | 方案编号、古树编号、养护类型 |
| 病虫害防治 | `pest_control` | 防治记录 | 防治编号、古树编号、害虫种类 |
| 空洞探测 | `cavity_detect` | 探测记录 | 探测编号、古树编号、探测方法 |
| 修剪记录 | `pruning_record` | 修剪记录 | 修剪编号、古树编号、修剪部位 |
| 支撑加固 | `support_install` | 加固记录 | 加固编号、古树编号、支撑类型 |
| 根系保护 | `root_protect` | 保护记录 | 记录编号、古树编号、根系裸露 |
| 树干测量 | `trunk_measure` | 测量记录 | 测量编号、古树编号、胸径CM |
| 叶片分析 | `leaf_analysis` | 分析记录 | 分析编号、古树编号、叶片含氮 |
| 灌溉记录 | `irrigation_log` | 灌溉记录 | 灌溉编号、古树编号、灌溉方式 |
| 铭牌管理 | `heritage_sign` | 铭牌档案 | 铭牌编号、古树编号、铭牌材质 |
| 光照条件 | `light_condition` | 光照记录 | 记录编号、古树编号、光照强度 |
| 风险评估 | `risk_assess` | 评估记录 | 评估编号、古树编号、倒伏风险 |
| 施肥方案 | `fertilizer_plan` | 施肥记录 | 施肥编号、古树编号、肥料类型 |
| 周边环境 | `surround_env` | 环境记录 | 记录编号、古树编号、硬化面积 |
| 繁殖培育 | `propagation` | 繁殖记录 | 繁殖编号、母树编号、繁殖方式 |
| 应急救护 | `emergency_rescue` | 救护记录 | 救护编号、古树编号、受灾类型 |
| 保护档案 | `archive_report` | 档案记录 | 档案编号、古树编号、档案类型 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 土检取样与交接（S44/S45 场景）

土壤检测的取样、交接 CSV、有机质更正签收、两班领用回执和施肥方案实际采用，统一收拢到
`app/services/soil_handover.py`（聚合状态存于 SQLite `json_collections` 表的
`soil_handover` 文档，与模块记录在同一写事务内联动），接口在
`app/routers/soil_handover.py`，前端控制台为「土检交接」页（`/soil-handover`）。

种子场景：同根区 `RZ-T2-E`（TREE-0002）的样本 **S44**（有机质 2.7%，id 44）与
**S45**（初测 1.6%，id 45）合成交接单 `HO-S44-S45`，冻结交接 CSV（旧表头含
`交接编号/根区编号/样本编号/检测编号/古树编号/有机质含量/.../采样说明/...`，
`采样说明` 单元格内含换行，CSV 用 `csv` 模块引号保留）发给一班、二班；
S44 首笔用量已由一班签领，原回执 `RC-S44-01` 保存当时含量 2.7%，此后不变。

办理规则（均有 `backend/tests/test_soil_handover_scenario.py` 覆盖，含真实并发）：

- 日常 `GET /api/soil_test` 与 `GET /api/soil_test/export` 的字段、成功响应和
  原表头（`id,检测编号,古树编号,有机质含量,pH值,速效氮,速效磷,检测人,检测日期,status`）
  保持原样；导出与交接 CSV 都完整保留带换行的单元格。
- 实验室更正 S45 有机质：`POST /api/soil_test/45/correction`（或
  `/api/soil_test/S45/correction`、`POST /api/soil-corrections`，也可走
  `POST /api/soil_test/45/actions {"action":"更正有机质",...}`）生成 `COR-S45-01`；
  土检签收：`POST /api/soil-corrections/COR-S45-01/sign`。签收后原登记与交接详情的
  「有效结论」为新值（2.4%），但冻结的交接 CSV 摘要仍停在旧值 1.6%。
- 领用提交：`POST /api/soil-handovers/HO-S44-S45/claim`（别名
  `/api/soil_test/handovers/{id}/claim`、`/api/soil-handovers/{id}/requisition` 等），
  体可带 `shift/班次`、`operator/领用人`、`quantity/用量`、`sample_code/样本` 或
  `samples:[{code,...}]`，以及所持旧浓度 `有机质含量`。写锁内按交接范围与既有有效回执
  核对：两个班并发抢同一剩余样本时只有一个有效回执（SQLite `BEGIN IMMEDIATE` 串行化），
  失败方收到 `ok:false` 且消息指明冲突回执与班次；回执快照使用当前已签收有效结论，
  请求携带的旧浓度只记入 `stale_basis/旧浓度依据`，绝不按旧浓度核销。
- 施肥方案原 `确认效果` 动作语义不变（`已施肥 → 效果良好`）；请求额外携带
  `handover_id/交接编号` 与样本选择时，`FertilizerPlanService` 改走交接核对：
  `POST /api/fertilizer_plan/4/actions {"action":"确认效果","handover_id":"HO-S44-S45",
  "sample_code":"S45","shift":"一班",...}`，成功后施肥记录写入 `采用样本/adopted_samples`
  （每个样本的有效结论、回执编号、更正编号、班次）与 `土检交接编号`。
  另有显式入口 `POST /api/fertilizer_plan/{id}/adopt`。从未刷新的旧交接单办理时，
  系统按更正后结论给予合规的一次领用。
- 重新接手：`GET /api/soil-handovers/HO-S44-S45` 返回 `remaining_samples`（未签领样本）、
  `corrected_entries`（被更正条目及签收状态）、`receipts`（原领取结果）与事件流；
  `GET /api/soil-handovers/HO-S44-S45/receipts` 供土检员按实际回执核对哪个班可继续、
  查看哪次更正；已有有效领用的样本不会再出现在余项中，后来者提交得到冲突拒绝。
  `GET /api/soil_test/S44` 回原登记可核对 S44 含量 2.7% 与 `领用记录`/`RC-S44-01` 一致。
- 交接 CSV 下载：`GET /api/soil_test/handovers/HO-S44-S45/csv`（或
  `/api/soil-handovers/{id}/csv`、`/api/soil_test/export?handover_id=HO-S44-S45`）。
- 新建交接：`POST /api/soil-handovers {"sample_codes":["S44","S45"]}`，要求同根区，
  同一样本组幂等返回原交接单。

测试：`cd backend && .venv/bin/python -m pytest tests/ -q`（66 个用例，含 23 个场景用例）。
