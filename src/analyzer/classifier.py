from __future__ import annotations

import asyncio

from ..config import config
from ..models.openai import AsyncOpenAIClient
from ..models.schemas import (
    PullRequestData,
    PRCategoryResult,
    RejectionReasonResult,
    StatisticalSummary,
    ClassificationResponse,
    RejectionResponse,
    PatternResponse,
)

# ── JSON 示例 ────────────────────────────────────────────

CLASSIFY_JSON_EXAMPLE = """{
  "categories": [
    {"pr_number": 123, "category": "bugfix", "confidence": 0.95, "summary": "修复登录页面token过期导致的闪退"},
    {"pr_number": 456, "category": "feature", "confidence": 0.88, "summary": "新增批量导出Excel功能"}
  ]
}"""

REJECTION_JSON_EXAMPLE = """{
  "rejections": [
    {"pr_number": 789, "reason": "stale", "explanation": "3个月无任何活动自动关闭"},
    {"pr_number": 101, "reason": "scope_mismatch", "explanation": "改动涉及项目范围之外的子系统"}
  ]
}"""

PATTERN_JSON_EXAMPLE = """{
  "patterns": [
    "文档类PR合并率最高(95%)，说明维护者欢迎文档贡献",
    "周末提交的PR审查延迟比工作日长2倍",
    "超过500行的PR合并率仅45%，远低于小PR的85%"
  ]
}"""

# ── System Prompts ───────────────────────────────────────

CLASSIFY_SYSTEM = f"""你是一位资深的开源项目代码审查专家。请分析以下 Pull Request 列表，对每个 PR 进行准确分类。

分类标准（严格互斥，每个 PR 只选一个最合适的）：
- feature: 新功能、新特性、新能力
- bugfix: 修复缺陷、修补漏洞
- docs: 文档、README、注释、示例的增删改
- refactor: 代码重构、结构调整，不改变外部行为
- ci: CI/CD 配置、构建脚本、GitHub Actions、测试基础设施
- dependency: 依赖库升级或替换
- performance: 性能优化、内存优化、加速
- other: 不属于以上任何类别

严格按以下 JSON 格式返回结果（这是唯一正确的格式）：
{CLASSIFY_JSON_EXAMPLE}

重要：categories 字段的值必须是数组，每个元素包含 pr_number(整数)、category(字符串)、confidence(小数)、summary(中文摘要)。"""

REJECTION_SYSTEM = f"""你是一位善于理解开源社区动态的分析专家。请分析以下被关闭但未合并的 Pull Request，判断每个 PR 被拒绝的最主要原因。

拒绝原因分类（选一个最合适的）：
- stale: 长期无活动被自动关闭，或维护者长期未响应
- duplicate: 与已有 PR 或 Issue 重复
- wont_fix: 维护者明确认为不需要、不合适或不予采纳
- scope_mismatch: 改动超出项目范围或不符合项目方向
- quality: 代码质量不达标、测试缺失、格式问题
- abandoned: 提交者自行放弃，不再跟进
- other: 以上均不适用

严格按以下 JSON 格式返回结果（这是唯一正确的格式）：
{REJECTION_JSON_EXAMPLE}

重要：rejections 字段的值必须是数组，每个元素包含 pr_number(整数)、reason(字符串)、explanation(中文解释)。"""

PATTERN_SYSTEM = f"""你是一位善于从数据中发现规律的数据科学家。请分析以下 PR 多维数据，发现有意义的规律和可操作的洞见。

请从以下角度交叉分析，而不仅仅是复述单变量统计：
- 哪类 PR 更容易被接受？哪类更容易被拒？为什么？
- 规模与接受率的关系是否随类别不同而变化？
- 时间维度上是否存在活跃期/低潮期？与项目里程碑的关系？
- 贡献者分布是否健康？是否存在单点依赖？
- 标签使用与管理行为的关联？
- bot 与人类贡献者的行为差异？
- 有没有发现异常 PR（规模极大但快速合并，或极小却被拒）？

要求：
1. 每条规律一句话（不超过 60 字），带关键数据支撑
2. 至少 3 条，最多 8 条
3. 优先报告有因果解释的发现，而非单纯描述
4. 不要重复"中位数X、均值Y"这种表格已有结论

严格按以下 JSON 格式返回：
{PATTERN_JSON_EXAMPLE}

重要：patterns 字段的值必须是字符串数组。"""


class PRClassifier:
    """使用 LLM 对 PR 进行分类、拒绝原因分析和规律发现。"""

    def __init__(self, llm: AsyncOpenAIClient):
        self._llm = llm

    # ── 分类 ──────────────────────────────────────────────

    async def classify(self, prs: list[PullRequestData]) -> list[PRCategoryResult]:
        if not prs:
            return []

        batches = self._batch(prs, config.LLM_BATCH_SIZE)
        results: list[PRCategoryResult] = []

        for i, batch in enumerate(batches):
            print(f"  🏷️  LLM 分类: 第 {i + 1}/{len(batches)} 批 ({len(batch)} 个)")
            items = await self._classify_batch(batch)
            if items:
                results.extend(items)
            if i < len(batches) - 1:
                await asyncio.sleep(1.5)
        return results

    async def _classify_batch(self, prs: list[PullRequestData]) -> list[PRCategoryResult]:
        user_text = self._format_pr_list(prs)
        user_text = f"请将以下 PR 按要求的 JSON 格式分类：\n\n{user_text}"
        messages = [
            {"role": "system", "content": CLASSIFY_SYSTEM},
            {"role": "user", "content": user_text},
        ]
        try:
            resp = await self._llm.call_json(
                messages,
                schema=ClassificationResponse,
                temperature=config.LLM_TEMPERATURE,
                max_tokens=4000,
            )
            return [
                PRCategoryResult(
                    pr_number=item.pr_number,
                    title=self._find_title(prs, item.pr_number),
                    category=item.category,
                    confidence=item.confidence,
                    summary=item.summary,
                )
                for item in resp.categories
            ]
        except Exception as e:
            print(f"  ⚠️ 分类失败: {e}")
            return []

    # ── 拒绝原因 ──────────────────────────────────────────

    async def analyze_rejections(self, prs: list[PullRequestData]) -> list[RejectionReasonResult]:
        if not prs:
            return []

        batches = self._batch(prs, config.LLM_BATCH_SIZE)
        results: list[RejectionReasonResult] = []

        for i, batch in enumerate(batches):
            print(f"  ❌ LLM 拒绝分析: 第 {i + 1}/{len(batches)} 批 ({len(batch)} 个)")
            items = await self._reject_batch(batch)
            if items:
                results.extend(items)
            if i < len(batches) - 1:
                await asyncio.sleep(1.5)
        return results

    async def _reject_batch(self, prs: list[PullRequestData]) -> list[RejectionReasonResult]:
        user_text = self._format_pr_list(prs)
        user_text = f"请分析以下被拒 PR 的拒绝原因，按要求的 JSON 格式返回：\n\n{user_text}"
        messages = [
            {"role": "system", "content": REJECTION_SYSTEM},
            {"role": "user", "content": user_text},
        ]
        try:
            resp = await self._llm.call_json(
                messages,
                schema=RejectionResponse,
                temperature=config.LLM_TEMPERATURE,
                max_tokens=4000,
            )
            return [
                RejectionReasonResult(
                    pr_number=item.pr_number,
                    title=self._find_title(prs, item.pr_number),
                    reason=item.reason,
                    explanation=item.explanation,
                )
                for item in resp.rejections
            ]
        except Exception as e:
            print(f"  ⚠️ 拒绝分析失败: {e}")
            return []

    # ── 规律发现 ──────────────────────────────────────────

    async def discover_patterns(
        self,
        stats: StatisticalSummary,
        categories: list[PRCategoryResult],
        rejections: list[RejectionReasonResult],
        cross_category_merge: list[dict] | None = None,
        cross_category_reject: list[dict] | None = None,
    ) -> list[str]:
        """输入多维交叉数据，让 LLM 发现深层规律。"""
        context_parts = [
            f"【基本数据】",
            f"总 PR: {stats.total_prs}（已结算: {stats.settled_count}，开放: {stats.open_count}）",
            f"已结算合并率: {stats.merge_rate:.1%}（{stats.merged_count} 合并 / {stats.settled_count} 已结算）",
            f"",
            f"【规模分布】",
            f"新增行——均值: {stats.avg_additions:.0f}，中位: {stats.median_additions:.0f}，P90: {stats.p90_additions:.0f}",
            f"改动文件——均值: {stats.avg_changed_files:.1f}，中位: {stats.median_changed_files:.0f}",
            f"规模区间: {stats.prs_by_size_range}",
            f"",
            f"【规模×合并】",
        ]
        for row in stats.size_vs_merge_table:
            rate_str = f"{row['rate']:.1%}" if row['rate'] is not None else "N/A"
            context_parts.append(
                f"  {row['range']}: {row['total']}个, 合并{row['merged']}个, 合并率{rate_str}"
            )
        context_parts.append("")

        if stats.avg_time_to_merge_hours is not None:
            context_parts.append(
                f"【审查效率】合并—平均: {stats.avg_time_to_merge_hours:.0f}h, "
                f"中位: {stats.median_time_to_merge_hours:.0f}h"
            )
        if stats.avg_time_to_close_hours is not None:
            context_parts.append(
                f"拒绝—平均: {stats.avg_time_to_close_hours:.0f}h, "
                f"中位: {stats.median_time_to_close_hours:.0f}h"
            )
        if stats.correlation_size_vs_merge is not None:
            warn = " [小样本警告]" if stats.corr_size_vs_merge_n < config.CORR_WARN_THRESHOLD else ""
            context_parts.append(
                f"规模-合并率 Pearson r={stats.correlation_size_vs_merge:.3f} "
                f"(n={stats.corr_size_vs_merge_n}){warn}"
            )
        if stats.correlation_size_vs_latency is not None:
            warn = " [小样本警告]" if stats.corr_size_vs_latency_n < config.CORR_WARN_THRESHOLD else ""
            context_parts.append(
                f"规模-延迟 Pearson r={stats.correlation_size_vs_latency:.3f} "
                f"(n={stats.corr_size_vs_latency_n}){warn}"
            )
        context_parts.append("")

        # 类别分布
        if categories:
            context_parts.append("【类别分布】")
            cat_counts: dict[str, int] = {}
            for c in categories:
                cat_counts[c.category] = cat_counts.get(c.category, 0) + 1
            for cat, cnt in sorted(cat_counts.items(), key=lambda x: -x[1]):
                context_parts.append(f"  {cat}: {cnt}个")
            context_parts.append("")

        # 交叉：类别×合并率
        if cross_category_merge:
            context_parts.append("【类别×合并率 交叉表】")
            for row in cross_category_merge:
                context_parts.append(
                    f"  {row['category']}: {row['count']}个, "
                    f"合并{row['merged']}个, 合并率{row['merge_rate']:.1%}"
                )
            context_parts.append("")

        # 拒绝原因
        if rejections:
            context_parts.append("【拒绝原因分布】")
            reason_counts: dict[str, int] = {}
            for r in rejections:
                reason_counts[r.reason] = reason_counts.get(r.reason, 0) + 1
            for reason, cnt in sorted(reason_counts.items(), key=lambda x: -x[1]):
                context_parts.append(f"  {reason}: {cnt}个")
            context_parts.append("")

        # 交叉：类别×拒绝原因
        if cross_category_reject:
            context_parts.append("【类别×拒绝原因 交叉表】")
            for row in cross_category_reject:
                context_parts.append(
                    f"  {row['category']}: {row.get('details', '')}"
                )
            context_parts.append("")

        # 标签分析
        if stats.labels and stats.labels.label_freq:
            context_parts.append("【高频标签 (top 10)】")
            top_labels = list(stats.labels.label_freq.items())[:10]
            for lb, cnt in top_labels:
                mr = stats.labels.label_merge_rates.get(lb)
                mr_str = f", 合并率{mr:.1%}" if mr is not None else ""
                context_parts.append(f"  {lb}: {cnt}次{mr_str}")
            context_parts.append("")

        # 作者分析
        author_type = stats.author_type
        if author_type:
            context_parts.append("【Bot vs 人类】")
            context_parts.append(f"  Bot PR: {author_type.get('bot_count', 0)}个")
            context_parts.append(f"  人类 PR: {author_type.get('human_count', 0)}个")
            if author_type.get("bot_merge_rate") is not None:
                context_parts.append(f"  Bot 合并率: {author_type['bot_merge_rate']:.1%}")
            if author_type.get("human_merge_rate") is not None:
                context_parts.append(f"  人类合并率: {author_type['human_merge_rate']:.1%}")
            if author_type.get("top_bots"):
                context_parts.append(f"  Top bots: {author_type['top_bots']}")
            context_parts.append("")

        # 贡献者集中度
        context_parts.append(f"【贡献者】基尼系数: {stats.gini_coefficient:.3f}")
        top_authors_str = ", ".join(f"{a}({n})" for a, n in stats.top_authors[:5])
        context_parts.append(f"  Top-5: {top_authors_str}")

        # 时间趋势（只给最近的几个时间段）
        periods = list(stats.prs_by_period.items())
        if periods:
            n_recent = min(6, len(periods))
            recent = periods[-n_recent:]
            context_parts.append(f"  最近{n_recent}个时段趋势: {dict(recent)}")

        context = "\n".join(context_parts)
        context = f"请根据以下多维数据发现深层规律，按 JSON 格式返回：\n\n{context}"
        print(f"  🔍 LLM 规律发现 ...")

        messages = [
            {"role": "system", "content": PATTERN_SYSTEM},
            {"role": "user", "content": context},
        ]
        try:
            resp = await self._llm.call_json(
                messages,
                schema=PatternResponse,
                temperature=0.5,
                max_tokens=2000,
            )
            return resp.patterns
        except Exception as e:
            print(f"  ⚠️ 规律发现失败: {e}")
            return []

    # ── helpers ───────────────────────────────────────────

    @staticmethod
    def _format_pr_list(prs: list[PullRequestData]) -> str:
        lines = []
        for p in prs:
            body_short = (p.body or "").strip().replace("\n", " ")[:200]
            lines.append(
                f"PR #{p.pr_number} | 标题: {p.title} | "
                f"作者: {p.author} | 状态: {p.state} | "
                f"合并: {'是' if p.merged else '否'} | "
                f"描述: {body_short or '(无)'}"
            )
        return "\n".join(lines)

    @staticmethod
    def _find_title(prs: list[PullRequestData], pr_number: int) -> str:
        for p in prs:
            if p.pr_number == pr_number:
                return p.title
        return f"PR #{pr_number}"

    @staticmethod
    def _batch(prs: list[PullRequestData], size: int) -> list[list[PullRequestData]]:
        return [prs[i : i + size] for i in range(0, len(prs), size)]