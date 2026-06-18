from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..config import config
from ..models.schemas import RepoAnalysisResult


GRAN_LABELS = {
    "month": "按月份", "quarter": "按季度",
    "halfyear": "按半年", "year": "按年份",
}


class Reporter:

    def __init__(self, output_dir: str):
        self._output_dir = Path(output_dir)

    def save_repo_report(self, result: RepoAnalysisResult) -> str:
        repo_dir = self._output_dir / result.repo_name.replace("/", "_")
        repo_dir.mkdir(parents=True, exist_ok=True)
        with open(repo_dir / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(result.model_dump(mode="json"), f, ensure_ascii=False, indent=2, default=str)
        md = self._build_markdown(result)
        md_path = repo_dir / "report.md"
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md)
        return str(md_path)

    def save_cross_report(self, results: list[RepoAnalysisResult]) -> str:
        cross_dir = self._output_dir / "cross_repo"
        cross_dir.mkdir(parents=True, exist_ok=True)
        md = self._build_cross_markdown(results)
        md_path = cross_dir / "comparison.md"
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md)
        return str(md_path)

    # ── 主报告 ──────────────────────────────────────────────

    def _build_markdown(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        parts = [
            self._section_overview(r),
            self._section_ai(r),
            self._section_yearly(r),
            self._section_size(r),
            self._section_time(r),
            self._section_review(r),
            self._section_contributors(r),
        ]
        if s.labels and s.labels.label_freq:
            parts.append(self._section_labels(r))
        if r.categories:
            parts.append(self._section_categories(r))
        if r.rejection_reasons:
            parts.append(self._section_rejections(r))
        if r.llm_patterns:
            parts.append(self._section_patterns(r))

        parts.append(
            f"---\n\n*报告由 PR Analyzer 自动生成 | "
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*"
        )

        return (
            f"# PR 分析报告: {r.repo_name}\n\n"
            f"> 分析时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | "
            f"PR 数: {s.total_prs} | 已结算: {s.settled_count} | "
            f"合并: {s.merged_count} | 关闭: {s.closed_count} | 开放: {s.open_count}\n"
        ) + "\n".join(parts)

    # ══════════════════════════════════════════════════════════
    #  一、基本概况
    # ══════════════════════════════════════════════════════════

    def _section_overview(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        lines = [
            "---\n\n## 一、基本概况\n",
            "| 指标 | 数值 |",
            "|------|------|",
            f"| 总 PR 数 | {s.total_prs} |",
            f"| 已结算 (merged+closed) | {s.settled_count} |",
            f"| 已合并 | {s.merged_count} |",
            f"| 已关闭(未合并) | {s.closed_count} |",
            f"| 开放中 | {s.open_count} |",
            f"| **已结算合并率** | **{s.merge_rate:.1%}** (仅统计已结算 PR) |",
        ]
        if s.open_count > 0:
            lines.append(f"| 开放占比 | {s.open_ratio:.0%} (开放中不计入合并率) |")
        lines.extend([
            f"| 贡献者数 | {len(s.author_pr_counts)} |",
            f"| 基尼系数 | {s.gini_coefficient:.3f} |",
            f"| 时间跨度 | {s.total_months} 个月 ({GRAN_LABELS.get(s.time_granularity, '')}) |",
            "",
        ])
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  二、AI 参与分析
    # ══════════════════════════════════════════════════════════

    def _section_ai(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        ai = s.ai_participation
        if ai.total_ai_prs == 0:
            return "---\n\n## 二、AI 参与分析\n\n> 未检测到 AI 参与的 PR。\n"

        lines = [
            "---\n\n## 二、AI 参与分析\n",
            "### AI PR 概况\n",
            "| 指标 | 数值 |",
            "|------|------|",
            f"| 检测到的 AI PR 总数 | {ai.total_ai_prs} ({ai.total_ai_prs / s.total_prs * 100:.1f}%) |",
            f"| AI PR 合并率 | {ai.ai_merge_rate:.1%}" if ai.ai_merge_rate is not None else "| AI PR 合并率 | N/A |",
            f"| 人类 PR 合并率 | {ai.human_merge_rate:.1%}" if ai.human_merge_rate is not None else "| 人类 PR 合并率 | N/A |",
            "",
        ]

        # AI 来源
        if ai.ai_sources:
            lines.append("### AI 来源分布\n")
            lines.append("| 来源 | PR 数 | 占比 |")
            lines.append("|------|-------|------|")
            total_ai = ai.total_ai_prs or 1
            for src, cnt in sorted(ai.ai_sources.items(), key=lambda x: -x[1]):
                lines.append(f"| {src} | {cnt} | {cnt / total_ai * 100:.0f}% |")
            lines.append("")

        # AI 作者
        if ai.ai_authors:
            lines.append("### AI 相关作者 Top 10\n")
            lines.append("| 排名 | 作者 | PR 数 |")
            lines.append("|------|------|-------|")
            for rank, (author, cnt) in enumerate(list(ai.ai_authors.items())[:10], 1):
                lines.append(f"| {rank} | {author} | {cnt} |")
            lines.append("")

        # AI 审查者
        if ai.ai_review_comments > 0:
            lines.append("### AI 审查评论\n")
            lines.append(f"检测到 {ai.ai_review_comments} 条疑似 AI 生成的审查评论。\n")
            if ai.ai_review_authors:
                lines.append("| 审查者 | 评论数 |")
                lines.append("|--------|--------|")
                for author, cnt in list(ai.ai_review_authors.items())[:10]:
                    lines.append(f"| {author} | {cnt} |")
                lines.append("")

        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  三、年度趋势
    # ══════════════════════════════════════════════════════════

    def _section_yearly(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        if not s.yearly_breakdown:
            return ""

        lines = [
            "---\n\n## 三、年度趋势\n",
            "| 年份 | 总 PR | 合并 | 关闭 | 合并率 | AI PR | AI 合并率 | 人类合并率 |",
            "|------|-------|------|------|--------|-------|-----------|------------|",
        ]
        for yr in s.yearly_breakdown:
            ai_count = yr.get("ai_count", 0)
            ai_mr = f"{yr['ai_merge_rate']:.1%}" if yr.get("ai_merge_rate") is not None else "N/A"
            human_mr = f"{yr['human_merge_rate']:.1%}" if yr.get("human_merge_rate") is not None else "N/A"
            lines.append(
                f"| {yr['year']} | {yr['total']} | {yr['merged']} | {yr['closed']} | "
                f"{yr['merge_rate']:.1%} | {ai_count} | {ai_mr} | {human_mr} |"
            )
        lines.append("")

        # AI 趋势解读
        ai_years_with_ai = [yr for yr in s.yearly_breakdown if yr.get("ai_count", 0) > 0]
        if len(ai_years_with_ai) >= 2:
            first_ai_yr = ai_years_with_ai[0]
            last_ai_yr = ai_years_with_ai[-1]
            delta = last_ai_yr["ai_count"] - first_ai_yr["ai_count"]
            if delta > 0:
                lines.append(f"> 📈 AI PR 从 {first_ai_yr['year']} 年的 {first_ai_yr['ai_count']} 个"
                             f"增长到 {last_ai_yr['year']} 年的 {last_ai_yr['ai_count']} 个，呈上升趋势。")
            elif delta < 0:
                lines.append(f"> 📉 AI PR 从 {first_ai_yr['year']} 年的 {first_ai_yr['ai_count']} 个"
                             f"下降到 {last_ai_yr['year']} 年的 {last_ai_yr['ai_count']} 个。")

        lines.append("")
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  四、PR 规模分布
    # ══════════════════════════════════════════════════════════

    def _section_size(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        section_num = 4 if s.yearly_breakdown else 3
        total_change = s.avg_additions + s.avg_deletions
        median_change = s.median_additions + s.median_deletions
        p90_change = s.p90_additions + s.p90_deletions

        lines = [
            f"---\n\n## {self._cn(section_num)}、PR 规模分布\n",
            "> 注：规模统计基于全量 PR 数据。\n",
            "### 代码行数\n",
            "| 指标 | 新增行 | 删除行 | 总变更行 | 文件数 |",
            "|------|--------|--------|----------|--------|",
            f"| 均值 | {s.avg_additions:.0f} | {s.avg_deletions:.0f} | {total_change:.0f} | {s.avg_changed_files:.1f} |",
            f"| 中位数 | {s.median_additions:.0f} | {s.median_deletions:.0f} | {median_change:.0f} | {s.median_changed_files:.0f} |",
            f"| P90 | {s.p90_additions:.0f} | {s.p90_deletions:.0f} | {p90_change:.0f} | — |",
            "",
            "### 规模区间分布\n",
            self._table_from_dict(s.prs_by_size_range, ["规模区间", "PR 数量"]),
            "",
        ]

        if s.size_vs_merge_table:
            lines.append("### 规模区间 × 合并率\n")
            lines.append("| 规模区间 | PR 数 | 已合并 | 合并率 |")
            lines.append("|----------|-------|--------|--------|")
            for row in s.size_vs_merge_table:
                rate_str = f"{row['rate']:.1%}" if row['rate'] is not None else "N/A"
                lines.append(f"| {row['range']} | {row['total']} | {row['merged']} | {rate_str} |")
            lines.append("")

        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  时间分布（自适应粒度）
    # ══════════════════════════════════════════════════════════

    def _section_time(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        section_num = 5 if s.yearly_breakdown else 4
        gran_label = GRAN_LABELS.get(s.time_granularity, "按月份")

        lines = [
            f"---\n\n## {self._cn(section_num)}、时间分布\n",
            f"时间跨度 {s.total_months} 个月，采用 **{gran_label}** 聚合。\n",
            f"### {gran_label}\n",
            self._table_from_dict(s.prs_by_period, ["时间", "PR 数"]),
            "",
            "### 按星期\n",
            self._table_from_dict(s.prs_by_day_of_week, ["星期", "PR 数"]),
            "",
        ]
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  审查效率
    # ══════════════════════════════════════════════════════════

    def _section_review(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        section_num = 6 if s.yearly_breakdown else 5
        lines = [f"---\n\n## {self._cn(section_num)}、审查效率\n"]

        if s.avg_time_to_merge_hours is not None:
            lines.extend([
                "### 合并延迟\n",
                "| 指标 | 数值 |",
                "|------|------|",
                f"| 平均 | {s.avg_time_to_merge_hours:.0f} 小时 ({s.avg_time_to_merge_hours / 24:.1f} 天) |",
                f"| 中位数 | {s.median_time_to_merge_hours:.0f} 小时 ({s.median_time_to_merge_hours / 24:.1f} 天) |",
                "",
            ])
        if s.avg_time_to_close_hours is not None and s.closed_count > 0:
            lines.extend([
                "### 关闭延迟（被拒 PR）\n",
                "| 指标 | 数值 |",
                "|------|------|",
                f"| 平均 | {s.avg_time_to_close_hours:.0f} 小时 ({s.avg_time_to_close_hours / 24:.1f} 天) |",
                f"| 中位数 | {s.median_time_to_close_hours:.0f} 小时 ({s.median_time_to_close_hours / 24:.1f} 天) |",
                "",
            ])

        lines.append("### 相关性分析\n")
        lines.append("| 指标 | 相关系数 | 样本量 | 解读 |")
        lines.append("|------|----------|--------|------|")

        def _corr_row(label, corr_val, n_val, interpret_fn):
            if corr_val is None:
                return f"| {label} | N/A | {n_val} | 样本不足 |"
            warn = " ⚠️" if n_val < config.CORR_WARN_THRESHOLD else ""
            return f"| {label} | {corr_val:.3f}{warn} | {n_val} | {interpret_fn(corr_val)} |"

        lines.append(_corr_row(
            "规模 vs 合并", s.correlation_size_vs_merge, s.corr_size_vs_merge_n,
            lambda v: "规模越大越难合并" if v < -0.1
            else ("无明显关系" if abs(v) < 0.1 else "规模越大越易合并"),
        ))
        lines.append(_corr_row(
            "规模 vs 合并延迟", s.correlation_size_vs_latency, s.corr_size_vs_latency_n,
            lambda v: "大规模审查更慢" if v > 0.1
            else ("无明显关系" if abs(v) < 0.1 else "大规模审查更快"),
        ))

        if s.corr_size_vs_merge_n < config.CORR_WARN_THRESHOLD and s.correlation_size_vs_merge is not None:
            lines.append(f"\n> ⚠️ 规模-合并相关性仅基于 {s.corr_size_vs_merge_n} 个样本，结论需谨慎对待。")
        if s.corr_size_vs_latency_n < config.CORR_WARN_THRESHOLD and s.correlation_size_vs_latency is not None:
            lines.append(f"\n> ⚠️ 规模-延迟相关性仅基于 {s.corr_size_vs_latency_n} 个样本，结论需谨慎对待。")
        lines.append("")
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  贡献者分析
    # ══════════════════════════════════════════════════════════

    def _section_contributors(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        section_num = 7 if s.yearly_breakdown else 6
        lines = [
            f"---\n\n## {self._cn(section_num)}、贡献者分析\n",
            "### Top 10 贡献者\n",
            "| 排名 | 作者 | PR 数 | 占比 |",
            "|------|------|-------|------|",
        ]
        for rank, (author, count) in enumerate(s.top_authors, 1):
            pct = count / s.total_prs * 100 if s.total_prs else 0
            lines.append(f"| {rank} | {author} | {count} | {pct:.1f}% |")
        lines.extend([
            "",
            f"**基尼系数**: {s.gini_coefficient:.3f}（接近 1 = 集中，接近 0 = 均匀）",
            "",
        ])
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  标签分析
    # ══════════════════════════════════════════════════════════

    def _section_labels(self, r: RepoAnalysisResult) -> str:
        s = r.stats
        lb = s.labels
        section_num = 8 if s.yearly_breakdown else 7
        lines = [
            f"---\n\n## {self._cn(section_num)}、标签分析\n",
            f"共 {lb.total_labels} 种标签，{lb.labeled_pr_count}/{s.total_prs} 个 PR 带有标签。\n",
            "### Top 15 标签频率\n",
            "| 标签 | 出现次数 | 关联合并率 |",
            "|------|----------|-----------|",
        ]
        for label, cnt in list(lb.label_freq.items())[:15]:
            mr = lb.label_merge_rates.get(label)
            mr_str = f"{mr:.1%}" if mr is not None else "样本不足"
            lines.append(f"| `{label}` | {cnt} | {mr_str} |")
        lines.append("")

        freq = lb.label_freq
        high_mr_labels = [
            (lbl, mr) for lbl, mr in lb.label_merge_rates.items()
            if mr >= 0.7 and freq.get(lbl, 0) >= 3
        ]
        low_mr_labels = [
            (lbl, mr) for lbl, mr in lb.label_merge_rates.items()
            if mr <= 0.3 and freq.get(lbl, 0) >= 3
        ]
        if high_mr_labels:
            ls = ", ".join(f"`{lbl}`({mr:.0%})" for lbl, mr in sorted(high_mr_labels, key=lambda x: -x[1])[:5])
            lines.append(f"🏆 高合并率标签: {ls}")
        if low_mr_labels:
            ls = ", ".join(f"`{lbl}`({mr:.0%})" for lbl, mr in sorted(low_mr_labels, key=lambda x: x[1])[:5])
            lines.append(f"⚠️ 低合并率标签: {ls}")
        lines.append("")
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  LLM 分类
    # ══════════════════════════════════════════════════════════

    def _section_categories(self, r: RepoAnalysisResult) -> str:
        section_num = 9 if r.stats.yearly_breakdown else 8
        cat_counts: dict[str, int] = {}
        for c in r.categories:
            cat_counts[c.category] = cat_counts.get(c.category, 0) + 1

        lines = [
            f"---\n\n## {self._cn(section_num)}、PR 类别分布 (LLM)\n",
            "> 注：类别分析基于 LLM 采样子集（{0} 个 PR），非全量。\n".format(len(r.categories)),
            "| 类别 | 数量 | 占比 |",
            "|------|------|------|",
        ]
        for cat, cnt in sorted(cat_counts.items(), key=lambda x: -x[1]):
            pct = cnt / max(len(r.categories), 1) * 100
            lines.append(f"| {cat} | {cnt} | {pct:.1f}% |")
        lines.append("")

        lines.append("### 各类别样例\n")
        shown = set()
        for c in r.categories:
            if c.category not in shown:
                shown.add(c.category)
                title_short = c.title[:60] + "..." if len(c.title) > 60 else c.title
                lines.append(f"- **{c.category}**: [{title_short}](#) — {c.summary}")

        if r.cross_category_merge:
            lines.append("")
            lines.append("### 类别 × 合并率\n")
            lines.append("| 类别 | 已结算数 | 合并数 | 合并率 |")
            lines.append("|------|----------|--------|--------|")
            for row in r.cross_category_merge:
                lines.append(
                    f"| {row['category']} | {row['count']} | "
                    f"{row['merged']} | {row['merge_rate']:.1%} |"
                )
            lines.append("")

        if r.cross_category_reject:
            lines.append("### 类别 × 拒绝原因\n")
            lines.append("| 类别 | 被拒数 | 原因明细 |")
            lines.append("|------|--------|----------|")
            for row in r.cross_category_reject:
                lines.append(f"| {row['category']} | {row['total_rejected']} | {row['details']} |")
            lines.append("")

        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  拒绝原因
    # ══════════════════════════════════════════════════════════

    def _section_rejections(self, r: RepoAnalysisResult) -> str:
        section_num = 10 if r.stats.yearly_breakdown else 9
        reason_counts: dict[str, int] = {}
        for rj in r.rejection_reasons:
            reason_counts[rj.reason] = reason_counts.get(rj.reason, 0) + 1

        lines = [
            f"---\n\n## {self._cn(section_num)}、拒绝原因分析 (LLM)\n",
            "### 拒绝原因分布\n",
            "| 原因 | 数量 | 占比 |",
            "|------|------|------|",
        ]
        total_rej = len(r.rejection_reasons)
        for reason, cnt in sorted(reason_counts.items(), key=lambda x: -x[1]):
            pct = f"{cnt / total_rej:.1%}" if total_rej else "—"
            lines.append(f"| {reason} | {cnt} | {pct} |")
        lines.append("")

        lines.append("### 拒绝案例详情\n")
        lines.append("| PR | 原因 | 解释 |")
        lines.append("|----|------|------|")
        for rj in r.rejection_reasons[:30]:  # 限制显示 30 条
            title_short = rj.title[:50] + "..." if len(rj.title) > 50 else rj.title
            lines.append(f"| [#{rj.pr_number}] {title_short} | {rj.reason} | {rj.explanation} |")
        if len(r.rejection_reasons) > 30:
            lines.append(f"| ... | 还有 {len(r.rejection_reasons) - 30} 条 | ... |")
        lines.append("")
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  LLM 规律
    # ══════════════════════════════════════════════════════════

    def _section_patterns(self, r: RepoAnalysisResult) -> str:
        section_num = 11 if r.stats.yearly_breakdown else 10
        lines = [f"---\n\n## {self._cn(section_num)}、LLM 发现的规律\n"]
        for i, p in enumerate(r.llm_patterns, 1):
            lines.append(f"{i}. {p}")
        lines.append("")
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════
    #  跨仓库对比
    # ══════════════════════════════════════════════════════════

    def _build_cross_markdown(self, results: list[RepoAnalysisResult]) -> str:
        lines = [
            "# 跨仓库 PR 对比分析\n",
            f"> 分析时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | 仓库数: {len(results)}\n",
            "---\n\n## 总体对比\n",
            "| 仓库 | PR 数 | 合并率 | 中位新增 | 中位合并 | 基尼 | AI PR | AI 合并率 |",
            "|------|-------|--------|----------|----------|------|-------|-----------|",
        ]
        for r in results:
            s = r.stats
            ai = s.ai_participation
            median_time = f"{s.median_time_to_merge_hours / 24:.1f}天" if s.median_time_to_merge_hours else "N/A"
            ai_pct = f"{ai.total_ai_prs} ({ai.total_ai_prs / max(s.total_prs, 1) * 100:.0f}%)" if ai.total_ai_prs else "0"
            ai_mr = f"{ai.ai_merge_rate:.1%}" if ai.ai_merge_rate is not None else "N/A"
            lines.append(
                f"| {r.repo_name} | {s.total_prs} | {s.merge_rate:.1%} | "
                f"{s.median_additions:.0f} | {median_time} | {s.gini_coefficient:.3f} | "
                f"{ai_pct} | {ai_mr} |"
            )
        lines.append("")

        # AI 对比解读
        lines.append("## AI 参与对比\n")
        for r in results:
            ai = r.stats.ai_participation
            if ai.total_ai_prs > 0:
                sources = ", ".join(f"{s}({c})" for s, c in list(ai.ai_sources.items())[:5])
                lines.append(f"**{r.repo_name}**: {ai.total_ai_prs} 个 AI PR，来源: {sources}。"
                             f"AI 合并率 {ai.ai_merge_rate if ai.ai_merge_rate else 'N/A'}，"
                             f"人类合并率 {ai.human_merge_rate if ai.human_merge_rate else 'N/A'}。\n")
            else:
                lines.append(f"**{r.repo_name}**: 未检测到 AI PR。\n")

        # 标签对比
        lines.append("## 高频标签对比\n")
        for r in results:
            if r.stats.labels and r.stats.labels.label_freq:
                top = list(r.stats.labels.label_freq.items())[:8]
                labels_str = ", ".join(f"`{lb}`({n})" for lb, n in top)
                lines.append(f"**{r.repo_name}**: {labels_str}\n")

        lines.extend([
            "---\n",
            f"*报告由 PR Analyzer 自动生成 | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*",
        ])
        return "\n".join(lines)

    # ══════════════════════════════════════════════════════════

    @staticmethod
    def _table_from_dict(d: dict[str, int], headers: list[str]) -> str:
        lines = [
            f"| {headers[0]} | {headers[1]} |",
            f"|{'--' * len(headers[0])}|{'--' * len(headers[1])}|",
        ]
        for k, v in d.items():
            lines.append(f"| {k} | {v} |")
        return "\n".join(lines)

    @staticmethod
    def _cn(n: int) -> str:
        """阿拉伯数字 → 中文数字 (1-20)。"""
        nums = ["", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
                "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十"]
        if 0 < n < len(nums):
            return nums[n]
        return str(n)