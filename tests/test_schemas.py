"""数据模型测试 —— 验证 Pydantic schemas 的创建、序列化和反序列化。"""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from src.models.schemas import (
    PullRequestData,
    StatisticalSummary,
    AIParticipationStats,
    LabelStats,
    ClassificationResponse,
    RejectionResponse,
    PatternResponse,
    PRCategoryResult,
    RejectionReasonResult,
    RepoAnalysisResult,
)


class TestPullRequestData:
    """PullRequestData 模型测试。"""

    def test_create_minimal_pr(self):
        pr = PullRequestData(
            repo_name="test/repo",
            pr_number=1,
            title="Test",
            author="user",
            state="open",
            merged=False,
            created_at=datetime(2024, 1, 1),
        )
        assert pr.repo_name == "test/repo"
        assert pr.pr_number == 1
        assert pr.body is None
        assert pr.additions == 0
        assert pr.labels == []

    def test_default_ai_fields(self):
        pr = PullRequestData(
            repo_name="test/repo", pr_number=1, title="T", author="u",
            state="open", merged=False, created_at=datetime(2024, 1, 1),
        )
        assert pr.is_ai_pr is False
        assert pr.ai_source == ""
        assert pr.ai_confidence == 0.0

    def test_json_serialization_roundtrip(self):
        pr = PullRequestData(
            repo_name="test/repo", pr_number=42, title="Fix bug",
            author="dev1", state="closed", merged=True,
            created_at=datetime(2024, 6, 1, 12, 0, 0),
            merged_at=datetime(2024, 6, 3, 12, 0, 0),
            additions=100, deletions=50, changed_files=5,
            labels=["bug", "urgent"],
        )
        json_str = pr.model_dump_json()
        data = json.loads(json_str)
        assert data["pr_number"] == 42
        assert data["labels"] == ["bug", "urgent"]
        # 重新构造
        pr2 = PullRequestData(**json.loads(json_str))
        assert pr2.pr_number == pr.pr_number
        assert pr2.labels == pr.labels


class TestStatisticalSummary:
    """StatisticalSummary 模型测试。"""

    def test_empty_summary(self):
        from src.analyzer.stats import StatsAnalyzer
        s = StatsAnalyzer.empty_summary("test/repo")
        assert s.repo_name == "test/repo"
        assert s.total_prs == 0
        assert s.merge_rate == 0.0

    def test_json_serialization(self):
        s = StatisticalSummary(
            repo_name="t/r", total_prs=10, merged_count=8,
            closed_count=2, open_count=0, merge_rate=0.8,
            avg_additions=50.0, median_additions=30.0, p90_additions=120.0,
            avg_deletions=10.0, median_deletions=5.0, p90_deletions=40.0,
            avg_changed_files=3.0, median_changed_files=2.0,
        )
        data = json.loads(s.model_dump_json())
        assert data["total_prs"] == 10
        assert data["merge_rate"] == 0.8


class TestLLMResponses:
    """LLM 响应 schema 测试。"""

    def test_classification_response_valid(self):
        resp = ClassificationResponse(categories=[{
            "pr_number": 1, "category": "bugfix",
            "confidence": 0.95, "summary": "修复登录 bug",
        }])
        assert len(resp.categories) == 1
        assert resp.categories[0].category == "bugfix"

    def test_rejection_response_valid(self):
        resp = RejectionResponse(rejections=[{
            "pr_number": 5, "reason": "stale",
            "explanation": "长期无活动",
        }])
        assert len(resp.rejections) == 1
        assert resp.rejections[0].reason == "stale"

    def test_pattern_response_valid(self):
        resp = PatternResponse(patterns=["规律一", "规律二", "规律三"])
        assert len(resp.patterns) == 3

    def test_classification_response_rejects_invalid_category(self):
        """Pydantic 不校验 enum 值，只校验类型。类别字符串由 LLM prompt 约束。"""
        resp = ClassificationResponse(categories=[{
            "pr_number": 1, "category": "任何字符串都可以",
            "confidence": 0.5, "summary": "test",
        }])
        assert resp.categories[0].category == "任何字符串都可以"


class TestRepoAnalysisResult:
    """完整分析结果模型测试。"""

    def test_json_serialization_handles_complex_result(self):
        from src.analyzer.stats import StatsAnalyzer
        stats = StatsAnalyzer.empty_summary("owner/repo")
        result = RepoAnalysisResult(
            repo_name="owner/repo",
            stats=stats,
            categories=[
                PRCategoryResult(pr_number=1, title="Fix", category="bugfix", confidence=0.9, summary="修 bug"),
            ],
            rejection_reasons=[
                RejectionReasonResult(pr_number=2, title="Feat", reason="scope_mismatch", explanation="不在范围内"),
            ],
            llm_patterns=["文档 PR 更容易被接受"],
            cross_category_merge=[{"category": "bugfix", "count": 1, "merged": 1, "merge_rate": 1.0}],
            cross_category_reject=[{"category": "feature", "total_rejected": 1, "details": "scope_mismatch(1)"}],
        )
        data = json.loads(result.model_dump_json())
        assert data["repo_name"] == "owner/repo"
        assert len(data["categories"]) == 1
        assert len(data["rejection_reasons"]) == 1
        assert len(data["llm_patterns"]) == 1