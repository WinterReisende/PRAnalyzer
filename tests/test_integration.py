"""集成测试 —— 验证完整分析 pipeline 端到端工作。

分三个级别：
  L1: 纯数据集成（无外部依赖，使用 Mock LLM）
  L2: 模块导入验证（所有模块可正确加载）
  L3: 真实 API 冒烟测试（需要 GITHUB_TOKEN，通过 --real-api 标记运行）
"""

from __future__ import annotations

import os
import json
import asyncio
import pytest

from src.models.schemas import PullRequestData, RepoAnalysisResult
from src.analyzer.stats import StatsAnalyzer
from src.analyzer.classifier import PRClassifier
from src.analyzer.reporter import Reporter
from src.fetcher.pr_fetcher import parse_repo_url, _raw_to_pr
from src.storage.sqlite_store import SQLiteStore
from src.config import config
from tests.conftest import MockAsyncOpenAIClient, make_pr_batch


# ════════════════════════════════════════════════════════════════
#  L1: Pipeline 集成（Mock LLM）
# ════════════════════════════════════════════════════════════════

class TestPipelineWithMockLLM:
    """通过 Mock LLM 测试完整 pipeline：统计 → 分类 → 报告生成。"""

    def test_full_pipeline_stats_only(self, sample_prs_small, tmp_path):
        """stats-only pipeline 应生成完整的统计报告。"""
        analyzer = StatsAnalyzer()
        reporter = Reporter(output_dir=str(tmp_path))

        stats = analyzer.analyze(sample_prs_small, "test/repo")
        result = RepoAnalysisResult(
            repo_name="test/repo", stats=stats,
            categories=[], rejection_reasons=[],
            llm_patterns=[], cross_category_merge=[],
            cross_category_reject=[],
        )

        md_path = reporter.save_repo_report(result)
        assert os.path.exists(md_path)
        with open(md_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "# PR 分析报告" in content
        assert "test/repo" in content
        assert str(stats.total_prs) in content

    def test_full_pipeline_with_mock_llm(self, sample_prs_small, tmp_path):
        """包含 Mock LLM 分类的完整 pipeline。"""
        mock = MockAsyncOpenAIClient()
        classifier = PRClassifier(llm=mock)
        analyzer = StatsAnalyzer()
        reporter = Reporter(output_dir=str(tmp_path))

        stats = analyzer.analyze(sample_prs_small, "test/repo")

        # 同步调用异步方法
        categories = asyncio.run(classifier.classify(sample_prs_small[:10]))
        assert len(categories) > 0

        result = RepoAnalysisResult(
            repo_name="test/repo", stats=stats,
            categories=categories, rejection_reasons=[],
            llm_patterns=[], cross_category_merge=[],
            cross_category_reject=[],
        )

        md_path = reporter.save_repo_report(result)
        assert os.path.exists(md_path)

    def test_analysis_json_output(self, sample_prs_small, tmp_path):
        """验证 analysis.json 输出是合法的 JSON 且包含关键字段。"""
        analyzer = StatsAnalyzer()
        reporter = Reporter(output_dir=str(tmp_path))

        stats = analyzer.analyze(sample_prs_small, "test/repo")
        result = RepoAnalysisResult(
            repo_name="test/repo", stats=stats,
            categories=[], rejection_reasons=[],
            llm_patterns=[], cross_category_merge=[],
            cross_category_reject=[],
        )

        reporter.save_repo_report(result)
        json_path = os.path.join(str(tmp_path), "test_repo", "analysis.json")
        assert os.path.exists(json_path)

        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data["repo_name"] == "test/repo"
        assert "stats" in data
        assert data["stats"]["total_prs"] == 30


# ════════════════════════════════════════════════════════════════
#  L2: 模块导入与基本功能验证
# ════════════════════════════════════════════════════════════════

class TestModuleImports:
    """验证所有核心模块可正确导入。"""

    def test_import_main_modules(self):
        import src.main
        import src.config
        assert src.main is not None

    def test_import_analyzer_modules(self):
        from src.analyzer import stats, classifier, reporter
        assert stats.StatsAnalyzer is not None
        assert classifier.PRClassifier is not None
        assert reporter.Reporter is not None

    def test_import_fetcher_modules(self):
        from src.fetcher import github_client, pr_fetcher
        assert github_client.GitHubClient is not None
        assert pr_fetcher.PRFetcher is not None

    def test_import_model_modules(self):
        from src.models import openai, schemas
        assert openai.AsyncOpenAIClient is not None
        assert schemas.PullRequestData is not None

    def test_import_storage_modules(self):
        from src.storage import sqlite_store
        assert sqlite_store.SQLiteStore is not None


class TestUtils:
    """工具函数测试。"""

    def test_parse_repo_url_standard(self):
        owner, repo = parse_repo_url("https://github.com/owner/repo")
        assert owner == "owner"
        assert repo == "repo"

    def test_parse_repo_url_no_protocol(self):
        owner, repo = parse_repo_url("github.com/owner/repo")
        assert owner == "owner"
        assert repo == "repo"

    def test_parse_repo_url_trailing_slash(self):
        owner, repo = parse_repo_url("https://github.com/owner/repo/")
        assert owner == "owner"
        assert repo == "repo"

    def test_parse_repo_url_raises_on_invalid(self):
        with pytest.raises(ValueError):
            parse_repo_url("not-a-valid-url")

    def test_raw_to_pr_basic(self):
        raw = {
            "number": 1, "title": "Test", "body": "Body text",
            "user": {"login": "dev"}, "state": "open", "merged": False,
            "created_at": "2024-01-01T00:00:00Z",
            "merged_at": None, "closed_at": None,
            "additions": 10, "deletions": 5, "changed_files": 3,
            "commits": 1, "labels": [{"name": "bug"}],
            "review_comments": 2, "comments": 3,
        }
        pr = _raw_to_pr(raw, "owner/repo")
        assert pr.repo_name == "owner/repo"
        assert pr.pr_number == 1
        assert pr.title == "Test"
        assert pr.author == "dev"
        assert pr.labels == ["bug"]
        assert pr.additions == 10
        assert pr.deletions == 5
        assert pr.changed_files == 3


class TestSQLiteStore:
    """SQLite 存储层测试。"""

    def test_create_and_retrieve_prs(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        store = SQLiteStore(db_path=db_path)

        prs = make_pr_batch(10, repo_name="test/repo")
        store.upsert_prs(prs)

        retrieved = store.get_prs("test/repo")
        assert len(retrieved) == 10
        assert retrieved[0].repo_name == "test/repo"

    def test_incremental_update(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        store = SQLiteStore(db_path=db_path)

        batch1 = make_pr_batch(5, repo_name="test/repo")
        store.upsert_prs(batch1)

        batch2 = make_pr_batch(3, repo_name="test/repo")
        # modify first one
        batch2[0].pr_number = 1
        batch2[0].title = "Updated title"
        store.upsert_prs(batch2)

        retrieved = store.get_prs("test/repo")
        assert len(retrieved) == 5  # still 5, no new PRs added
        # find the updated one
        updated = [r for r in retrieved if r.pr_number == 1][0]
        assert updated.title == "Updated title"

    def test_get_pr_count(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        store = SQLiteStore(db_path=db_path)

        prs = make_pr_batch(7, repo_name="test/repo")
        store.upsert_prs(prs)

        assert store.get_pr_count("test/repo") == 7
        assert store.get_pr_count("nonexistent/repo") == 0


# ════════════════════════════════════════════════════════════════
#  L3: 真实 API 冒烟测试（需显式标记）
# ════════════════════════════════════════════════════════════════

real_api = pytest.mark.skipif(
    not os.getenv("GITHUB_TOKEN"),
    reason="需要 GITHUB_TOKEN 环境变量才能运行真实 API 测试",
)


class TestRealAPISmoke:
    """真实 GitHub API 冒烟测试 —— 仅在设置 GITHUB_TOKEN 时运行。"""

    @real_api
    def test_fetch_small_repo_prs(self):
        """对一个小型仓库获取 PR 列表，验证不抛出异常。"""
        from src.fetcher.github_client import GitHubClient
        from src.fetcher.pr_fetcher import PRFetcher
        from src.storage.sqlite_store import SQLiteStore

        async def _run():
            client = GitHubClient(token=os.environ["GITHUB_TOKEN"])
            # 使用内存 SQLite 避免影响本地缓存
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
                db_path = f.name
            try:
                store = SQLiteStore(db_path=db_path)
                fetcher = PRFetcher(client=client, store=store)
                # jingyaogong/minimind 是一个小型仓库
                prs = await fetcher.fetch_all("https://github.com/jingyaogong/minimind")
                assert len(prs) > 0
                assert all(isinstance(p, PullRequestData) for p in prs)
            finally:
                store.close()
                await client.close()
                try:
                    os.unlink(db_path)
                except OSError:
                    pass

        asyncio.run(_run())

    @real_api
    def test_main_stats_only_smoke(self):
        """运行 main() stats-only 模式，验证不崩溃且生成输出文件。"""
        import tempfile

        async def _run():
            from src.main import main
            # 使用临时目录避免污染本地 output
            import src.config as cfg
            original_output = cfg.config.OUTPUT_DIR
            original_db = cfg.config.DB_PATH
            tmp = tempfile.mkdtemp()
            try:
                cfg.config.OUTPUT_DIR = tmp
                cfg.config.DB_PATH = os.path.join(tmp, "test.db")
                await main(
                    repos=["https://github.com/jingyaogong/minimind"],
                    stats_only=True,
                )
                # 验证输出文件存在
                output_dir = os.path.join(tmp, "jingyaogong_minimind")
                assert os.path.exists(os.path.join(output_dir, "report.md"))
                assert os.path.exists(os.path.join(output_dir, "analysis.json"))
            finally:
                cfg.config.OUTPUT_DIR = original_output
                cfg.config.DB_PATH = original_db

        asyncio.run(_run())