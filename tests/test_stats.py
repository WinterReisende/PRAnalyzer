"""统计函数确定性测试 —— 验证 StatsAnalyzer 各个方法的数学正确性。

这些测试不依赖网络、LLM 或外部服务，是纯计算验证。
"""

from __future__ import annotations

import math
import pytest
from datetime import datetime
from src.analyzer.stats import StatsAnalyzer, _detect_ai_pr, _is_review_ai


class TestBasicStatistics:
    """均值、百分位、基尼系数、Pearson 相关性等基础统计函数。"""

    def test_mean_positive_values(self):
        assert StatsAnalyzer._mean([1.0, 2.0, 3.0]) == 2.0

    def test_mean_empty_list(self):
        assert StatsAnalyzer._mean([]) == 0.0

    def test_mean_single_value(self):
        assert StatsAnalyzer._mean([5.0]) == 5.0

    def test_percentile_median_even_length(self):
        """偶数长度数组的中位数。"""
        result = StatsAnalyzer._percentile([1.0, 2.0, 3.0, 4.0], 50)
        assert result == 2.5

    def test_percentile_median_odd_length(self):
        """奇数长度数组的中位数。"""
        result = StatsAnalyzer._percentile([1.0, 2.0, 3.0, 4.0, 5.0], 50)
        assert result == 3.0

    def test_percentile_p90(self):
        vals = list(range(1, 101))  # 1..100
        p90 = StatsAnalyzer._percentile(vals, 90)
        assert 89.0 <= p90 <= 91.0  # 约 90.1

    def test_percentile_empty(self):
        assert StatsAnalyzer._percentile([], 50) == 0.0

    def test_gini_perfect_equality(self):
        """完全均匀分布 → 基尼 ≈ 0。"""
        g = StatsAnalyzer._gini([10.0, 10.0, 10.0, 10.0])
        assert g == 0.0

    def test_gini_perfect_inequality(self):
        """极端集中分布 → 基尼接近 1。"""
        g = StatsAnalyzer._gini([100.0, 0.0, 0.0, 0.0])
        assert abs(g - 0.75) < 0.01  # n=4 时极值为 (n-1)/n = 0.75

    def test_gini_single_value(self):
        assert StatsAnalyzer._gini([5.0]) == 0.0

    def test_gini_empty(self):
        assert StatsAnalyzer._gini([]) == 0.0

    def test_pearson_perfect_positive(self):
        r = StatsAnalyzer._pearson([1.0, 2.0, 3.0], [2.0, 4.0, 6.0])
        assert r is not None
        assert abs(r - 1.0) < 0.001

    def test_pearson_perfect_negative(self):
        r = StatsAnalyzer._pearson([1.0, 2.0, 3.0], [3.0, 2.0, 1.0])
        assert r is not None
        assert abs(r + 1.0) < 0.001

    def test_pearson_insufficient_samples(self):
        """少于 3 个样本点时返回 None。"""
        r = StatsAnalyzer._pearson([1.0, 2.0], [1.0, 2.0])
        assert r is None

    def test_pearson_zero_variance(self):
        """零方差变量 → 返回 0.0。"""
        r = StatsAnalyzer._pearson([5.0, 5.0, 5.0], [1.0, 2.0, 3.0])
        assert r == 0.0


class TestAIDetection:
    """AI 参与检测规则测试。"""

    def test_detect_copilot_by_author(self):
        is_ai, source, conf = _detect_ai_pr("github-copilot", "")
        assert is_ai is True
        assert source == "copilot"
        assert conf == 0.9

    def test_detect_claude_by_body(self):
        is_ai, source, conf = _detect_ai_pr("human-dev", "Co-authored-by: Claude Code")
        assert is_ai is True
        assert source == "claude"
        assert conf == 0.85

    def test_detect_gemini_by_author(self):
        is_ai, source, conf = _detect_ai_pr("gemini-ai-bot", "")
        assert is_ai is True
        assert source == "gemini"
        assert conf == 0.9

    def test_detect_dependabot_as_bot(self):
        is_ai, source, conf = _detect_ai_pr("dependabot[bot]", "")
        assert is_ai is True
        assert source == "bot"
        assert conf == 0.95

    def test_detect_github_actions_as_bot(self):
        is_ai, source, conf = _detect_ai_pr("github-actions[bot]", "")
        assert is_ai is True
        assert source == "bot"

    def test_human_author_not_detected(self):
        is_ai, source, conf = _detect_ai_pr("john-doe", "Fixes #123")
        assert is_ai is False
        assert source == ""

    def test_review_ai_detects_copilot(self):
        assert _is_review_ai("copilot-review") is True

    def test_review_ai_detects_claude(self):
        assert _is_review_ai("claude-code-assist") is True

    def test_review_ai_ignores_human(self):
        assert _is_review_ai("senior-reviewer") is False


class TestStatsAnalyzer:
    """StatsAnalyzer.analyze() 集成测试（纯数据，无外部依赖）。"""

    @pytest.fixture
    def analyzer(self):
        return StatsAnalyzer()

    def test_analyze_empty_returns_empty_summary(self, analyzer):
        result = analyzer.analyze([], "test/repo")
        assert result.total_prs == 0
        assert result.repo_name == "test/repo"

    def test_analyze_small_dataset(self, analyzer, sample_prs_tiny):
        result = analyzer.analyze(sample_prs_tiny, "test/repo")
        assert result.total_prs == 5
        assert result.settled_count == 5
        assert result.merged_count == 5
        assert result.merge_rate == 1.0
        assert result.median_additions > 0
        assert result.gini_coefficient >= 0.0
        assert result.time_granularity in ("month", "quarter", "halfyear", "year")
        assert len(result.top_authors) > 0

    def test_analyze_with_ai_detection(self, analyzer, sample_prs_with_ai):
        result = analyzer.analyze(sample_prs_with_ai, "test/repo")
        ai = result.ai_participation
        assert ai.total_ai_prs > 0
        # bot PRs + copilot PRs + claude PRs
        assert ai.total_ai_prs >= 8
        assert "bot" in ai.ai_sources or "copilot" in ai.ai_sources or "claude" in ai.ai_sources

    def test_analyze_mixed_states(self, analyzer, sample_prs_small):
        result = analyzer.analyze(sample_prs_small, "test/repo")
        assert result.total_prs == 30
        # 20 merged + 5 closed-not-merged + 5 open
        assert result.merged_count == 20
        assert result.closed_count == 5
        assert result.open_count == 5
        # 已结算合并率 = 20/25 = 0.8
        assert abs(result.merge_rate - 0.8) < 0.01

    def test_analyze_computes_correlations(self, analyzer, sample_prs_small):
        result = analyzer.analyze(sample_prs_small, "test/repo")
        # 25 个已结算样本 → 应该能计算规模-合并相关性
        assert result.corr_size_vs_merge_n == 25
        if result.corr_size_vs_merge_n >= 3:
            assert result.correlation_size_vs_merge is not None

    def test_analyze_includes_size_distribution(self, analyzer, sample_prs_tiny):
        result = analyzer.analyze(sample_prs_tiny, "test/repo")
        assert len(result.prs_by_size_range) > 0
        total_classified = sum(result.prs_by_size_range.values())
        assert total_classified == 5

    def test_analyze_computes_day_of_week(self, analyzer, sample_prs_tiny):
        result = analyzer.analyze(sample_prs_tiny, "test/repo")
        assert len(result.prs_by_day_of_week) == 7  # 7 days
        total = sum(result.prs_by_day_of_week.values())
        assert total == 5

    def test_empty_summary_class_method(self):
        s = StatsAnalyzer.empty_summary("foo/bar")
        assert s.repo_name == "foo/bar"
        assert s.total_prs == 0
        assert s.merge_rate == 0.0


class TestStatsMathematicalProperties:
    """统计函数的数学性质验证。"""

    def test_percentile_min_is_min(self):
        """第 0 百分位 = 最小值。"""
        vals = [5.0, 3.0, 8.0, 1.0]
        assert StatsAnalyzer._percentile(vals, 0) == 1.0

    def test_percentile_max_is_max(self):
        """第 100 百分位 = 最大值。"""
        vals = [5.0, 3.0, 8.0, 1.0]
        assert StatsAnalyzer._percentile(vals, 100) == 8.0

    def test_mean_in_range(self):
        vals = [1.0, 10.0]
        m = StatsAnalyzer._mean(vals)
        assert 1.0 <= m <= 10.0

    def test_gini_monotonic_with_inequality(self):
        """更集中的分布 → 更高的基尼系数。"""
        g1 = StatsAnalyzer._gini([25.0, 25.0, 25.0, 25.0])
        g2 = StatsAnalyzer._gini([90.0, 3.0, 5.0, 2.0])
        assert g2 > g1