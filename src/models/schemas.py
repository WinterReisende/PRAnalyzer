from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel


# ── 原始 PR 数据 ───────────────────────────────────────────

class PullRequestData(BaseModel):
    repo_name: str
    pr_number: int
    title: str
    body: str | None = None
    author: str
    state: str
    merged: bool
    created_at: datetime
    merged_at: datetime | None = None
    closed_at: datetime | None = None
    additions: int = 0
    deletions: int = 0
    changed_files: int = 0
    commits: int = 0
    labels: list[str] = []
    review_comments: int = 0
    comments: int = 0

    # AI 检测缓存字段（由 stats 填充）
    is_ai_pr: bool = False
    ai_source: str = ""       # copilot / claude / gemini / bot / other
    ai_confidence: float = 0.0  # 0-1


# ── AI 参与分析 ───────────────────────────────────────────

class AIParticipationStats(BaseModel):
    total_ai_prs: int = 0
    ai_merge_rate: float | None = None
    human_merge_rate: float | None = None
    ai_authors: dict[str, int] = {}          # AI 作者 → PR 数
    ai_sources: dict[str, int] = {}           # copilot/claude/gemini/bot → 数量
    yearly_trend: list[dict] = []             # [{year, ai_count, ai_merge_rate, human_merge_rate}]
    ai_review_comments: int = 0               # 检测到的 AI 审查评论数
    ai_review_authors: dict[str, int] = {}    # AI 审查者 → 评论数


class YearlyBreakdown(BaseModel):
    year: int
    total: int
    merged: int
    closed: int
    merge_rate: float
    ai_pr_count: int = 0
    ai_merge_rate: float | None = None
    human_merge_rate: float | None = None


# ── 标签分析 ──────────────────────────────────────────────

class LabelStats(BaseModel):
    total_labels: int = 0
    labeled_pr_count: int = 0
    label_freq: dict[str, int] = {}
    label_merge_rates: dict[str, float] = {}


# ── 统计结果 ──────────────────────────────────────────────

class StatisticalSummary(BaseModel):
    repo_name: str
    total_prs: int
    settled_count: int = 0
    merged_count: int
    closed_count: int
    open_count: int
    merge_rate: float
    open_ratio: float = 0.0

    # 规模统计（基于有详情的 PR）
    avg_additions: float
    median_additions: float
    p90_additions: float
    avg_deletions: float
    median_deletions: float
    p90_deletions: float
    avg_changed_files: float
    median_changed_files: float
    detail_pr_count: int = 0       # 有详情数据的 PR 数

    # 时间统计
    avg_time_to_merge_hours: float | None = None
    median_time_to_merge_hours: float | None = None
    avg_time_to_close_hours: float | None = None
    median_time_to_close_hours: float | None = None

    # 自适应时间粒度
    time_granularity: str = "month"     # month / quarter / halfyear / year
    total_months: int = 0
    prs_by_period: dict[str, int] = {}  # 按月/季度/半年/年 → PR 数
    prs_by_day_of_week: dict[str, int] = {}

    # 规模分布
    prs_by_size_range: dict[str, int] = {}

    # 年度细分
    yearly_breakdown: list[dict] = []   # [{year, total, merged, closed, merge_rate, ai_count, ai_merge_rate}]

    # 作者统计
    author_pr_counts: dict[str, int] = {}
    gini_coefficient: float = 0.0
    top_authors: list[tuple[str, int]] = []

    # 相关性（附带样本量）
    correlation_size_vs_merge: float | None = None
    correlation_size_vs_latency: float | None = None
    corr_size_vs_merge_n: int = 0
    corr_size_vs_latency_n: int = 0

    # 标签分析
    labels: LabelStats = LabelStats()

    # AI 参与
    ai_participation: AIParticipationStats = AIParticipationStats()

    # 作者类型
    author_type: dict = {}

    # 规模区间 × 合并
    size_vs_merge_table: list[dict] = []

    # LLM 填充
    category_counts: dict[str, int] = {}
    category_merge_rates: dict[str, float] = {}


# ── LLM 分类结果 ──────────────────────────────────────────

class PRCategoryResult(BaseModel):
    pr_number: int
    title: str
    category: str
    confidence: float
    summary: str


class RejectionReasonResult(BaseModel):
    pr_number: int
    title: str
    reason: str
    explanation: str


# ── LLM JSON 响应模式 ─────────────────────────────────────

class _ClassificationItem(BaseModel):
    pr_number: int
    category: str
    confidence: float
    summary: str


class ClassificationResponse(BaseModel):
    categories: list[_ClassificationItem]


class _RejectionItem(BaseModel):
    pr_number: int
    reason: str
    explanation: str


class RejectionResponse(BaseModel):
    rejections: list[_RejectionItem]


class PatternResponse(BaseModel):
    patterns: list[str]


# ── 完整分析结果 ──────────────────────────────────────────

class RepoAnalysisResult(BaseModel):
    repo_name: str
    stats: StatisticalSummary
    categories: list[PRCategoryResult] = []
    rejection_reasons: list[RejectionReasonResult] = []
    llm_patterns: list[str] = []
    cross_category_merge: list[dict] = []
    cross_category_reject: list[dict] = []