# PR Analyzer

基于统计方法与 LLM 的 GitHub Pull Request 多维度分析工具。

## 功能

- **全量统计** — 拉取仓库全部 PR（上限可配），不消耗 LLM 资源
- **LLM 深度分析** — 对采样子集做 PR 分类、拒绝原因推断、规律发现
- **AI 参与检测** — 自动识别 Copilot / Claude / Gemini / Bot 生成的 PR 和审查评论
- **自适应时间粒度** — 根据仓库历史跨度自动选择按月/季度/半年/年聚合
- **跨仓库对比** — 多仓库横向比较合并率、规模、贡献者集中度、AI 接受度
- **Docker 支持** — 一键构建、运行、测试，环境完全隔离
- **Stats-only 模式** — 仅运行统计层，完全免费，无须 LLM API

---

## 快速开始（本地）

### 环境要求

- Python 3.11+
- GitHub Personal Access Token（[创建地址](https://github.com/settings/tokens)）
- DeepSeek API Key（可选，仅 LLM 分析需要）

### 安装与配置

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 创建 .env 文件
```

`.env` 文件内容：

```env
GITHUB_TOKEN=github_pat_xxxxxxxxxxxxxxxx
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxxxxxx   # 可选，跳过 LLM 则不需要
LLM_MODEL=deepseek-v4-flash
```

### 运行

```bash
# 全量分析（统计 + LLM），需要 DeepSeek API
python -m src.main

# 仅统计模式（免费，不调用 LLM）
python -m src.main --stats-only

# 分析指定仓库
python -m src.main https://github.com/user/repo --stats-only
```

---

## Docker 部署

### 构建镜像

```bash
docker build -t pr-analyzer .
```

### 运行分析

```bash
# Stats-only 模式（免费，推荐日常使用）
docker run --rm \
  -e GITHUB_TOKEN=$GITHUB_TOKEN \
  -v $(pwd)/output:/app/output \
  pr-analyzer \
  https://github.com/owner/repo --stats-only

# 全量分析（需 DeepSeek API）
docker run --rm \
  -e GITHUB_TOKEN=$GITHUB_TOKEN \
  -e DEEPSEEK_API_KEY=$DEEPSEEK_API_KEY \
  -v $(pwd)/output:/app/output \
  pr-analyzer \
  https://github.com/owner/repo

# 不指定仓库则使用默认列表（3 个仓库）
docker run --rm \
  -e GITHUB_TOKEN=$GITHUB_TOKEN \
  -v $(pwd)/output:/app/output \
  pr-analyzer --stats-only
```

### 运行测试

```bash
# 纯数据测试（74 个，不需要任何 API，<1 秒完成）
docker run --rm --entrypoint python pr-analyzer \
  -m pytest tests/ -v -k "not real_api"

# 完整测试（含真实 GitHub API，需 GITHUB_TOKEN）
docker run --rm \
  -e GITHUB_TOKEN=$GITHUB_TOKEN \
  --entrypoint python pr-analyzer \
  -m pytest tests/ -v

# 仅看测试结果摘要
docker run --rm --entrypoint python pr-analyzer \
  -m pytest tests/ -v -k "not real_api" --tb=line -q
```

### 多 Commit 回归测试

```bash
# 测试最近 3 个 commit（自动构建 Docker 镜像 + 跑测试 + 冒烟验证）
export GITHUB_TOKEN=your_token
./scripts/test_commits.sh 3

# 测试最近 5 个 commit
./scripts/test_commits.sh 5
```

脚本对每个 commit 执行：构建镜像 → 纯数据单元测试 → 真实 API 冒烟测试 → 输出对比。

---

## Docker Hub 访问问题与镜像配置

### 问题背景

Docker 默认从 `registry-1.docker.io`（Docker Hub）拉取基础镜像。在中国大陆，该域名存在以下问题：

- DNS 解析到的 IP（如 `103.39.76.66`、`157.240.18.18`）被 GFW 阻断
- TCP 443 端口连接超时，表现为 `dial tcp ... connectex: A connection attempt failed`

因此直接执行 `docker build` 会在 `FROM python:3.11-slim` 这一步失败。

### 解决方案：配置 Registry Mirror

编辑 Docker Desktop 的 daemon 配置文件：

**Windows** — `%USERPROFILE%\.docker\daemon.json`  
**Linux / macOS** — `/etc/docker/daemon.json`

```json
{
  "registry-mirrors": [
    "https://docker.m.daocloud.io",
    "https://dockerhub.icu",
    "https://docker.chenby.cn"
  ]
}
```

添加后重启 Docker Desktop 使配置生效。如果某个镜像源不可用，Docker 会自动尝试列表中的下一个。

### 验证镜像源是否可达

```bash
curl -I --connect-timeout 5 https://docker.m.daocloud.io
# HTTP 302 表示可达
```

### 备选方案：手动拉取然后打标签

如果 registry-mirrors 配置不生效，可以直接从镜像源拉取并打标签：

```bash
# 从 Daocloud 镜像源拉取
docker pull docker.m.daocloud.io/library/python:3.11-slim

# 打标签为 Docker 官方名称
docker tag docker.m.daocloud.io/library/python:3.11-slim python:3.11-slim
```

本项目 Dockerfile 已配置为直接从 `docker.m.daocloud.io` 拉取基础镜像，因此**按本 README 的 Dockerfile 构建不需要额外配置**。

### pip 镜像

Dockerfile 中已配置清华 pip 镜像源 (`pypi.tuna.tsinghua.edu.cn`)，构建时安装 Python 包也不会遇到网络问题。

---

## Stats-only 模式

`--stats-only` 模式仅执行统计层分析（阶段 1-2），跳过 LLM 分类、拒绝原因分析和规律发现（阶段 3-5）。

| 对比维度 | Stats-only | 全量模式 |
|----------|-----------|----------|
| **费用** | 免费（仅 GitHub API，免费额度充足） | 需要 DeepSeek API 费用 |
| **分析时长** | ~30s/仓库 | ~2min/仓库 |
| **覆盖 PR 数** | 全量（最多 200/仓库） | 采样 60 个 |
| **输出章节** | 1-8 章（基本概况 ~ 标签分析） | 全部 11 章 |
| **确定性** | 完全确定（纯数学计算） | LLM 输出有随机性 |

**两种启用方式：**

```bash
# 方式 1：CLI 参数
python -m src.main --stats-only
docker run ... pr-analyzer owner/repo --stats-only

# 方式 2：环境变量（Docker 默认即为 stats-only）
STATS_ONLY=1 python -m src.main
docker run ... -e STATS_ONLY=1 pr-analyzer owner/repo
```

> Docker 镜像的 `CMD` 默认设为 `--stats-only`，直接 `docker run pr-analyzer` 不会产生 LLM 费用。

---

## 测试体系

测试代码与工具一起打包在 Docker 镜像中，保证不可变性。对任意版本的镜像运行测试，结果可重现。

### 测试架构

| 层级 | 文件 | 测试数 | 依赖 | 说明 |
|------|------|--------|------|------|
| **L1: 数学验证** | `test_stats.py` | 29 | 无 | 均值/中位数/基尼/Pearson 正确性 |
| **L2: 数据模型** | `test_schemas.py` | 10 | 无 | Pydantic 序列化/反序列化 |
| **L3: 配置验证** | `test_config.py` | 12 | 无 | 默认值、类型、校验逻辑 |
| **L4: 集成（Mock）** | `test_integration.py` | 13 | 无 | 完整 pipeline + Mock LLM |
| **L5: 真实 API** | `test_integration.py` | 3 | GitHub Token | 真实 API 拉取 + 端到端冒烟 |

### 测试能检测什么

| 可检测 | 不可检测 |
|--------|----------|
| 工具自身崩溃（退出码非 0） | 被分析仓库的代码质量 |
| 统计回归（合并率/基尼系数等数值剧烈偏离） | LLM 分类准确度（无 ground truth） |
| GitHub API 兼容性变化（401/403/5xx） | LLM 输出质量波动 |
| 配置参数破坏（MAX_FETCH 等变更导致异常） | 外部仓库的 bug |
| 依赖版本冲突（import 失败） | — |
| SQLite 缓存读写正确性 | — |

### 关键测试：统计函数确定性

统计层所有函数都是纯数学运算——相同输入必然产生相同输出。这是回归测试的核心：

- `_mean`、`_percentile`、`_gini`、`_pearson` — 数学性质验证（完美正/负相关、零方差、极端分布）
- `_detect_ai_pr` — AI 检测规则验证（作者名匹配、body 模式匹配）
- `StatsAnalyzer.analyze()` — 端到端统计 pipeline 验证

任何对这些函数的修改都会导致测试失败，从而捕获意外的行为变化。

---

## 使用方式

### 命令行参数

| 参数 | 说明 |
|------|------|
| `repos`（位置参数，可选） | GitHub 仓库地址，留空则使用默认列表 |
| `--stats-only` | 仅运行统计阶段，不调用 LLM |

### URL 格式

- `https://github.com/owner/repo`（完整 URL）
- `github.com/owner/repo`（省略协议）

### 环境变量

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `GITHUB_TOKEN` | GitHub Personal Access Token | 无（必填） |
| `DEEPSEEK_API_KEY` | DeepSeek API Key（stats-only 模式下不需要） | 无 |
| `LLM_MODEL` | LLM 模型名称 | `deepseek-v4-flash` |
| `STATS_ONLY` | 设为 `1`/`true`/`yes` 跳过 LLM | `false` |

---

## 输出结构

```
output/
├── {repo_name}/           # 每个仓库一个目录
│   ├── report.md          # Markdown 分析报告
│   └── analysis.json      # 机器可读的完整分析数据
└── cross_repo/
    └── comparison.md      # 跨仓库对比报告（仅当分析 ≥2 个仓库时生成）
```

### 报告章节

| 章节 | 内容 | 数据来源 |
|------|------|----------|
| 一、基本概况 | PR 总数、合并率、贡献者数、基尼系数 | 全量统计 |
| 二、AI 参与分析 | AI PR 数量/来源/合并率、AI 审查者 | 全量统计 |
| 三、年度趋势 | 逐年 PR 数、合并率、AI 占比变化 | 全量统计 |
| 四、规模分布 | 代码行数/文件数统计、规模区间×合并率 | 全量统计 |
| 五、时间分布 | 自适应粒度时间序列、星期分布 | 全量统计 |
| 六、审查效率 | 合并延迟、关闭延迟、相关性分析 | 全量统计 |
| 七、贡献者分析 | Top 10 贡献者、集中度 | 全量统计 |
| 八、标签分析 | 高频标签、标签关联合并率 | 全量统计 |
| 九、类别分布 | PR 分类（feature/bugfix/docs 等） | LLM 采样 |
| 十、拒绝原因 | 被拒 PR 的原因归因 | LLM 采样 |
| 十一、规律发现 | 交叉维度洞察与可操作建议 | LLM 采样 |

> 第 9-11 章仅在非 stats-only 模式下生成。

---

## 配置参考

`src/config.py` 中的关键参数：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `MAX_FETCH` | 200 | 每仓库最多拉取的 PR 数 |
| `LLM_SAMPLE` | 60 | 从全量 PR 中采样用于 LLM 分析的数量 |
| `LLM_BATCH_SIZE` | 20 | LLM 每批处理的 PR 数 |
| `LLM_TEMPERATURE` | 0.3 | LLM 温度参数 |
| `STATS_ONLY` | `false` | 跳过 LLM 阶段，仅运行统计 |
| `CORR_WARN_THRESHOLD` | 10 | 相关性计算样本量低于此值时在报告中警告 |
| `TIME_GRAN_MONTHLY` | 18 | 时间跨度 ≤18 月时按月聚合 |
| `TIME_GRAN_QUARTERLY` | 48 | ≤48 月时按季度 |
| `TIME_GRAN_HALFYEAR` | 96 | ≤96 月时按半年，否则按年 |

---

## 项目架构

```
src/
├── main.py                    # 入口，CLI 参数解析，流程编排
├── config.py                  # 集中配置管理
├── fetcher/
│   ├── github_client.py       # 异步 GitHub REST API 封装（令牌桶限流）
│   └── pr_fetcher.py          # 全量 PR 采集 + 分层采样
├── storage/
│   └── sqlite_store.py        # SQLite 本地缓存（增量更新）
├── analyzer/
│   ├── stats.py               # 纯统计：AI 检测、分布、相关性、标签
│   ├── classifier.py          # LLM 驱动：分类、拒绝分析、规律发现
│   └── reporter.py            # Markdown + JSON 报告生成
├── models/
│   ├── openai.py              # AsyncOpenAI 兼容客户端（重试、JSON 解析）
│   └── schemas.py             # Pydantic 数据模型
└── utils/
    └── repo_list.py           # 默认仓库列表
```

## 分析维度

### 统计层（全量 PR，无 LLM 成本）

| 维度 | 方法 |
|------|------|
| 时间分布 | 自适应粒度聚合（月/季/半年/年）、星期分布 |
| 规模分布 | 均值/中位数/P90、9 级规模区间、规模×合并率交叉 |
| 合并率 | 已结算 PR 合并率、年度变化 |
| 审查延迟 | 合并延迟、拒绝延迟分布 |
| 贡献者 | Top-N、基尼系数、Bot vs 人类 |
| 标签 | 频率分布、标签关联合并率 |
| AI 参与 | AI PR 检测、AI 来源分布、年度 AI 趋势、AI 审查者 |
| 相关性 | Pearson 相关（规模 vs 合并/延迟），小样本自动警告 |

### LLM 层（采样子集，约 60 个 PR/仓库）

| 维度 | 说明 |
|------|------|
| PR 分类 | feature / bugfix / docs / refactor / ci / dependency / performance / other |
| 拒绝原因 | stale / duplicate / wont_fix / scope_mismatch / quality / abandoned / other |
| 规律发现 | 交叉维度洞察（类别×合并率、类别×拒绝原因等） |

### AI 检测规则

通过三层信号识别 AI 参与：

```
作者名匹配:  Copilot, claude-*, gemini-*, [bot], dependabot, codecov, ...
PR 正文匹配: "Generated by Claude", "Co-authored-by: Claude", "Created with Copilot", ...
审查者匹配:  检查 PR review 评论者是否为 AI bot 账号
```

## License

MIT