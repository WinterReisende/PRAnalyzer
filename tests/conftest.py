"""pytest 共享 fixtures：Mock LLM 客户端 + 测试数据工厂。"""

from __future__ import annotations

import pytest
from datetime import datetime, timedelta


# ════════════════════════════════════════════════════════════════
#  Mock LLM 客户端
# ════════════════════════════════════════════════════════════════

class MockLLMResponse:
    """模拟 LLM 的结构化 JSON 响应。"""

    @staticmethod
    def classify_batch(pr_numbers: list[int]) -> dict:
        """返回 ClassificationResponse 兼容的 dict。"""
        categories = []
        for i, n in enumerate(pr_numbers):
            cat = ["bugfix", "feature", "docs", "refactor", "ci", "dependency", "performance", "other"][i % 8]
            categories.append({
                "pr_number": n,
                "category": cat,
                "confidence": 0.85 + (i % 15) / 100,
                "summary": f"Mock 分类摘要 #{n}",
            })
        return {"categories": categories}

    @staticmethod
    def rejection_batch(pr_numbers: list[int]) -> dict:
        reasons = ["stale", "duplicate", "wont_fix", "scope_mismatch", "quality", "abandoned", "other"]
        rejections = []
        for i, n in enumerate(pr_numbers):
            rejections.append({
                "pr_number": n,
                "reason": reasons[i % len(reasons)],
                "explanation": f"Mock 拒绝原因解释 #{n}",
            })
        return {"rejections": rejections}

    @staticmethod
    def discover_patterns() -> dict:
        return {
            "patterns": [
                "文档类 PR 合并率最高 (95%)，维护者欢迎文档贡献",
                "周末提交的 PR 审查延迟比工作日长 2 倍",
                "超过 500 行的 PR 合并率仅 45%，远低于小 PR 的 85%",
            ]
        }


class MockAsyncOpenAIClient:
    """完全离线的 Mock LLM 客户端，不发起任何网络请求。"""

    def __init__(self, model: str = "mock", api_key: str | None = None, base_url: str | None = None):
        self.model = model
        self.total_calls = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_reasoning_tokens = 0
        self.usage_history: list[dict] = []
        self._call_log: list[dict] = []  # 记录每次调用参数，供断言使用

    @property
    def provider(self) -> str:
        return "mock"

    @property
    def stats(self) -> dict:
        return {
            "total_calls": self.total_calls,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_reasoning_tokens": self.total_reasoning_tokens,
            "total_tokens": self.total_tokens,
            "usage_history": self.usage_history,
            "model": self.model,
            "provider": "mock",
            "call_log": self._call_log,
        }

    @property
    def total_tokens(self) -> int:
        return self.total_prompt_tokens + self.total_completion_tokens + self.total_reasoning_tokens

    async def chat(self, messages, temperature=0.7, max_tokens=12000, max_retries=3, response_format=None):
        self.total_calls += 1
        self._call_log.append({"method": "chat", "messages": messages})
        return '{"status": "ok"}'

    async def call_json(self, messages, schema, max_retries=3, temperature=0.7, max_tokens=10000):
        self.total_calls += 1
        self._call_log.append({"method": "call_json", "schema": schema.__name__})
        # 根据调用上下文推断应返回的数据类型
        schema_name = schema.__name__
        if "Classification" in schema_name:
            # 从 user message 中提取 PR 编号
            data = MockLLMResponse.classify_batch([101, 102, 103])
        elif "Rejection" in schema_name:
            data = MockLLMResponse.rejection_batch([201, 202])
        elif "Pattern" in schema_name:
            data = MockLLMResponse.discover_patterns()
        else:
            data = {}
        self.total_prompt_tokens += 500
        self.total_completion_tokens += 200
        self.usage_history.append({
            "prompt_tokens": 500, "completion_tokens": 200,
            "reasoning_tokens": 0, "total_tokens": 700,
        })
        return schema(**data)


# ════════════════════════════════════════════════════════════════
#  PullRequestData 工厂
# ════════════════════════════════════════════════════════════════

def make_pr(
    pr_number: int,
    repo_name: str = "test/mock-repo",
    title: str = "",
    author: str = "test-user",
    state: str = "closed",
    merged: bool = True,
    additions: int = 50,
    deletions: int = 10,
    changed_files: int = 3,
    created_at: datetime | None = None,
    merged_at: datetime | None = None,
    body: str | None = None,
    labels: list[str] | None = None,
    review_comments: int = 0,
    comments: int = 0,
    commits: int = 1,
) -> "PullRequestData":
    """创建单个 PullRequestData 实例的工厂函数。"""
    from src.models.schemas import PullRequestData

    base = datetime(2024, 1, 1)
    created = created_at or (base + timedelta(days=pr_number))
    merged_dt = merged_at or (created + timedelta(days=2)) if merged else None

    return PullRequestData(
        repo_name=repo_name,
        pr_number=pr_number,
        title=title or f"Test PR #{pr_number}",
        body=body or f"This is a test PR body for #{pr_number}.",
        author=author,
        state=state,
        merged=merged,
        created_at=created,
        merged_at=merged_dt,
        closed_at=merged_dt if merged else (created + timedelta(days=5)),
        additions=additions,
        deletions=deletions,
        changed_files=changed_files,
        commits=commits,
        labels=labels or [],
        review_comments=review_comments,
        comments=comments,
    )


def make_pr_batch(count: int, **defaults) -> list:
    """批量创建 PullRequestData 列表。"""
    return [make_pr(pr_number=i + 1, **defaults) for i in range(count)]


# ════════════════════════════════════════════════════════════════
#  Pytest fixtures
# ════════════════════════════════════════════════════════════════

@pytest.fixture
def mock_llm() -> MockAsyncOpenAIClient:
    """提供 Mock LLM 客户端，不发起任何网络请求。"""
    return MockAsyncOpenAIClient()


@pytest.fixture
def sample_prs_small() -> list:
    """小型 PR 数据集（30 个，混合状态）。"""
    prs = []
    for i in range(30):
        if i < 20:
            prs.append(make_pr(i + 1, merged=True, additions=30 + i * 5))
        elif i < 25:
            prs.append(make_pr(i + 1, merged=False, state="closed", additions=100 + i))
        else:
            prs.append(make_pr(i + 1, merged=False, state="open", additions=10 + i))
    return prs


@pytest.fixture
def sample_prs_tiny() -> list:
    """微型 PR 数据集（5 个，全部已合并）。"""
    return [make_pr(i + 1, merged=True, additions=10 * (i + 1)) for i in range(5)]


@pytest.fixture
def sample_prs_with_ai() -> list:
    """包含 AI 参与标记的 PR 数据集。"""
    prs = []
    # 5 个 bot PR
    for i in range(5):
        prs.append(make_pr(i + 1, author=f"dependabot[bot]", body="Bump version", merged=True))
    # 3 个 copilot PR
    for i in range(5, 8):
        prs.append(make_pr(i + 1, author=f"user{i}", body="Created with GitHub Copilot", merged=True))
    # 2 个 claude PR
    for i in range(8, 10):
        prs.append(make_pr(i + 1, author="claude-assistant", body="Co-authored-by: Claude", merged=True))
    # 15 个人类 PR
    for i in range(10, 25):
        prs.append(make_pr(i + 1, author=f"human-dev-{i}", merged=i < 20))
    return prs