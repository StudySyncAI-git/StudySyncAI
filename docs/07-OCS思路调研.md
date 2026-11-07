# OCS（ocsjs）思路调研

> 调研日期：2026-11-07 · 来源：[ocsjs/ocsjs](https://github.com/ocsjs/ocsjs)（dev 分支源码实测阅读）
> 结论先行：**架构可学，功能不学**。OCS 的核心是题库自动答题/刷课（我们 PRD §6/§7 的红线），但其「页面路由表 + 平台适配器」架构、新版超星的接口情报、以及「浏览器伴生采集」模式的可行性证明，对我们有直接价值。

---

## 一、OCS 是什么、怎么组织的

- **形态**：油猴/脚本猫用户脚本（TS + Vue3 面板 + Vite 构建），运行在用户自己的浏览器页面上下文里
- **monorepo 结构**：
  - `packages/core` —— 框架层：OCSWorker（答题调度）、answer-wrapper（答案匹配）、worker/resolvers（题型解析器：单选/多选/判断/填空）、dom/request 工具
  - `packages/scripts` —— 平台适配层：`projects/cx.ts`（超星）、`zhs.ts`（智慧树）、`icve/zjy/yuketang/icourse.ts` + 公共层 `common.ts`/`background.ts`
- **页面路由表模式**（最值得学）：每个平台适配器导出「URL 模式 → 页面类型 → 处理器」的声明式路由，例如超星：

| 页面类型 | URL 特征 |
|---|---|
| 作业作答页 | `/mooc2/work/dowork` |
| 作业查看 | `/work/view` |
| 考试整卷预览 | `/mooc2/exam/preview` |
| 新版考试页 | `mooc-ans/exam/test/reVersionTestStartNew` |
| 任务点（章节）页 | `/knowledge/cards` |
| 新版学习页 | `chaoxing.com/mooc2-ans/mycourse` |
| 课程目录 | `chaoxing.com/mooc-ans/course/\d+.html` |

## 二、对 StudySync AI 的四项直接收获

### 1. 新版作业接口情报（V0.0 遗留问题的钥匙）🔑

OCS **已彻底放弃旧版超星**——检测到旧版页面（`mooc2=0`、`work/getAllWork`、`work/doHomeWorkNew`、`exam/test?`）时强制重定向新版（URL 参数 `mooc2=1` + `newMooc=true`）。这证实：
- V0.0 实测旧版 `mooc2/work/list` 返回空的根本原因：**该接口属已废弃的旧版体系**
- 新版作业链路的页面/接口线索：**`work/getAllWork`（列表）**、`work/doHomeWorkNew`、`/mooc2/work/dowork`（作答）
- V0.2 行动项：带登录态请求新版 `work/getAllWork`（mooc-ans/mooc2-ans 域）验证响应结构，纳入接口清单

### 2. 浏览器伴生采集模式（新增为 FR-1.12，P2）

OCS 用多年稳定性证明「页面上下文内脚本」这条路对超星长期可行。我们的**合规变体**：
- 一个极简的用户脚本/扩展：只读观察者，不注入答题、不改 DOM 行为
- 当用户正常浏览学习通时，脚本从页面数据中识别作业/考试事件，POST 到本机后端（127.0.0.1）
- **零凭据处理**（用浏览器自身登录态）、**零额外自动化流量**（用户看什么才采集什么）——比轮询更保守的补充数据源
- 定位：轮询模式的补充与降级路径（特别是轮询接口失效时，用户正常使用即完成采集）

### 3. 页面路由表 → Provider 页面识别规范

把「URL 模式 → 页面类型」表复用为 `providers/chaoxing/pages.py` 的声明式配置，供 V0.2/V0.3 的详情页解析与 FR-1.12 伴生脚本共用。

### 4. 风险情报两条

- **加密字体（font-cxsecret）**：超星对页面文字使用 FRB2 打包的加密字体做反爬混淆（OCS 维护离线特征表解密）。影响：**V1.1 知识库若从页面渲染文本抽取资料内容可能拿到乱码** → 新增风险 R13；缓解：优先走接口/文件下载源，页面文本抽取仅为兜底
- **风控实证**：OCS 面板自带警告「高倍速/夜间大量运行可能导致学习记录清空/回退，超星后台可见学习时长」，并处理人脸识别检测——印证风险登记册 R2 的真实性；我们只读低频的策略与此证据一致

## 三、明确不采纳的部分（红线对照）

| OCS 能力 | 不采纳原因 |
|---|---|
| OCSWorker + 题库 answerer 自动答题 | PRD 红线：不做自动作答 |
| 倍速播放/自动刷任务点 | PRD 红线：不做刷课 |
| font-decrypt 用于还原题目作答 | 仅登记为资料抽取风险，不用于答题 |
| 多账号/批量 | PRD 红线：单账号自用 |

## 四、落地动作清单

- [x] PRD 新增 FR-1.12 浏览器伴生采集（P2）
- [x] 风险登记册新增 R13 加密字体（V1.1）
- [x] 接口清单 V0.2 行动项补充 `work/getAllWork` 线索
- [ ] V0.2：实测新版作业接口
- [ ] V1.0 后评估：是否实现伴生采集用户脚本
