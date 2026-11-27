# 古建筑修缮管理平台

文保工程师、工匠和监理共同管理古建筑修缮工序，审核修缮方案，签收变更后按确认版施工。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/StartWorkObstacleView.vue  开工障碍视图（清单/派发/复查）
│   ├── src/domain/startWorkObstacle.ts  开工障碍领域类型
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/start_work.py  开工障碍清单/派发/发布依据复查接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/start_work_obstacle.py  开工清单与补办事项领域逻辑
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
| 建筑勘查 | `building_survey` | 勘查记录 | 建筑名称、勘查部位、病害类型 |
| 修缮方案 | `restoration_plan` | 修缮方案 | 方案编号、对应勘查、修缮工艺 |
| 材料核验 | `material_verify` | 材料核验单 | 材料名称、规格型号、供应商 |
| 工匠分配 | `craftsman_assign` | 工匠分配单 | 工匠姓名、技艺类别、资质等级、施工区域 |
| 工序编排 | `work_sequence` | 工序卡 | 工序名称、前置工序、所需工匠、施工区域 |
| 质量检查 | `quality_inspect` | 检查记录 | 检查工序、检查项目、技术标准 |
| 历史图纸 | `historical_drawing` | 历史图纸 | 图纸编号、绘制年代、绘制内容 |
| 构件登记 | `component_registry` | 构件档案 | 构件名称、所属建筑、材质类型 |
| 环境监测 | `env_monitor` | 监测数据 | 监测位置、温度读数、湿度读数 |
| 修缮日志 | `restoration_log` | 施工日志 | 施工日期、对应工序、施工内容 |
| 验收记录 | `acceptance_record` | 验收报告 | 验收工序、验收标准、验收结论 |
| 修缮支出 | `funding_use` | 支出记录 | 支出项目、支出类别、预算金额 |
| 档案归档 | `archive_mgmt` | 修缮档案 | 档案名称、档案类别、形成日期 |
| 专家评审 | `expert_review` | 评审意见 | 评审方案、专家姓名、专业领域 |
| 安全交底 | `safety_briefing` | 交底记录 | 交底工序、施工区域、危险源、防护措施 |
| 施工排期 | `construction_schedule` | 排期计划 | 计划工序、施工区域、开始日期、结束日期 |
| 变更签证 | `change_order` | 变更签证单 | 变更事项、变更原因、影响工序 |
| 竣工总结 | `completion_summary` | 竣工报告 | 修缮项目、开工日期、竣工日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，用于承载真实业务差异并维持36题位容量。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 开工障碍视图

工序编排页每行的「开工清单」和侧栏「开工障碍」进入同一张视图，按
「工序名称 + 施工区域」定位选中工序，分别列出：前置工序、签认交底、当班工匠。

- 缺项可当场派发「补交底」或「补到岗」事项；事项办结会写回排期的「开工待办」。
- 正在补办（待交底/已交底）的交底只显示补办进度，不能和已签认交底抵扣同一个缺项。
- 同名工序分处北廊、南廊时按施工区域分开核验，一处的补办结果不放行另一处。
- 施工排期发布时用品检清单核验资格并固化「开工核验依据」；发布时仍在途的迟到补签
  记为「未采纳」，发布后在排期行点「查看核验依据」可按原依据复查当前差异。
- 补交底签认与排期发布并发时按工序共享锁串行，只产生一份核验依据。
- 已办结的补到岗事项不会重复派发；先办完到岗再提交发布，排期仍会指出缺哪份交底。

相关接口：

```text
GET  /api/start-work/checklist?工序名称=&施工区域=
GET  /api/start-work/checklist/{工序卡id}
POST /api/start-work/dispatch   {"values": {"工序名称","施工区域","缺项类型","缺项标识","责任人"}}
GET  /api/start-work/release/{排期id}
```

领域：应用开发
子方向：web前端/全栈开发
