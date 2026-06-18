"""PR Analyzer 主入口 —— 两阶段：全量统计 + 采样 LLM 分析。

用法:
    python -m src.main                          # 使用默认仓库列表
    python -m src.main <url1> [url2] ...        # 分析指定仓库
"""

from __future__ import annotations

import argparse
import asyncio
import re
import time
from collections import defaultdict

from .config import config
from .fetcher.github_client import GitHubClient
from .fetcher.pr_fetcher import PRFetcher
from .storage.sqlite_store import SQLiteStore
from .analyzer.stats import StatsAnalyzer
from .analyzer.classifier import PRClassifier
from .analyzer.reporter import Reporter
from .models.openai import AsyncOpenAIClient
from .models.schemas import RepoAnalysisResult, PullRequestData
from .utils.repo_list import REPO_LIST


async def fetch_ai_reviews(
    client: GitHubClient, prs: list[PullRequestData],
) -> dict[int, list[str]]:
    """为抽样 PR 获取审查者列表，检测 AI 审查评论。最多检查 60 个 PR。"""
    data: dict[int, list[str]] = {}
    limit = min(len(prs), 60)
    sem = asyncio.Semaphore(5)

    async def fetch_one(pr_number: int, owner: str, repo: str) -> None:
        async with sem:
            for attempt in range(2):
                try:
                    reviews = await client.list_pr_reviews(owner, repo, pr_number)
                    reviewers = []
                    for rv in reviews:
                        user = rv.get("user")
                        if user and user.get("login"):
                            reviewers.append(user["login"])
                    if reviewers:
                        data[pr_number] = reviewers
                    return
                except Exception:
                    await asyncio.sleep(2 * (attempt + 1))

    tasks = []
    for p in prs[:limit]:
        owner, repo = p.repo_name.split("/")
        tasks.append(asyncio.create_task(fetch_one(p.pr_number, owner, repo)))

    await asyncio.gather(*tasks, return_exceptions=True)
    return data


async def analyze_repo(
    repo_url: str,
    fetcher: PRFetcher,
    gh_client: GitHubClient,
    stats_analyzer: StatsAnalyzer,
    classifier: PRClassifier | None,
    reporter: Reporter,
    stats_only: bool = False,
) -> RepoAnalysisResult:
    repo_name = repo_url.rstrip("/").split("/")[-2] + "/" + repo_url.rstrip("/").split("/")[-1]
    print(f"\n{'=' * 60}")
    print(f"📊 开始分析: {repo_name}")
    print(f"{'=' * 60}")

    # ════════════════════════════════════════════════════════
    # Phase 1: 全量数据采集（用于统计）
    # ════════════════════════════════════════════════════════
    print(f"\n[1/5] 全量 PR 采集 ...")
    all_prs = await fetcher.fetch_all(repo_url)
    if not all_prs:
        print(f"  ⚠️ {repo_name} 无 PR 数据，跳过")
        return RepoAnalysisResult(repo_name=repo_name, stats=StatsAnalyzer.empty_summary(repo_name))

    # 采样 LLM 子集
    llm_prs = fetcher.sample_for_llm(all_prs)
    settled_llm = sum(1 for p in llm_prs if p.merged or p.state == "closed")
    print(f"  📊 统计覆盖: {len(all_prs)} 个 PR（全量）")
    print(f"  🤖 LLM 采样: {len(llm_prs)} 个 PR（已结算 {settled_llm}）")

    # 获取 AI 审查数据（仅对 LLM 子集）
    print(f"  🔎 检查 AI 审查评论 ...")
    ai_reviews = await fetch_ai_reviews(gh_client, llm_prs)
    total_ai_reviews = sum(len(v) for v in ai_reviews.values())
    print(f"  🔎 AI 审查评论: {total_ai_reviews} 条")

    # ════════════════════════════════════════════════════════
    # Phase 2: 全量统计分析
    # ════════════════════════════════════════════════════════
    print(f"\n[2/5] 全量统计分析 ...")
    stats = stats_analyzer.analyze(all_prs, repo_name, ai_review_data=ai_reviews)
    settled_note = f"（已结算 {stats.settled_count} 个）" if stats.open_count > 0 else ""
    print(f"  📈 合并率: {stats.merge_rate:.1%}{settled_note} | "
          f"中位新增: {stats.median_additions:.0f} 行 | "
          f"中位文件: {stats.median_changed_files:.0f} | "
          f"基尼: {stats.gini_coefficient:.3f}")
    ai = stats.ai_participation
    if ai.total_ai_prs > 0:
        print(f"  🤖 AI PR: {ai.total_ai_prs} 个 | AI 合并率: {ai.ai_merge_rate} | "
              f"人类合并率: {ai.human_merge_rate}")
        if ai.ai_sources:
            print(f"  🤖 AI 来源: {dict(ai.ai_sources)}")
    if ai.ai_review_comments > 0:
        print(f"  💬 AI 审查者: {dict(ai.ai_review_authors)}")
    print(f"  📅 时间粒度: {stats.time_granularity} ({stats.total_months} 个月)")
    if stats.yearly_breakdown:
        for yr in stats.yearly_breakdown[-3:]:
            ai_str = f"AI {yr.get('ai_count', 0)}个" if yr.get('ai_count', 0) > 0 else ""
            print(f"    {yr['year']}: {yr['total']} PR, 合并率 {yr['merge_rate']:.1%} {ai_str}")

    # ════════════════════════════════════════════════════════
    # Phase 3-5: LLM 分析（仅对采样子集）
    # ════════════════════════════════════════════════════════
    categories: list = []
    rejection_reasons: list = []
    patterns: list[str] = []
    cross_cat_merge_cooked: list[dict] = []
    cross_cat_reject: list[dict] = []

    if not stats_only and classifier is not None:
        print(f"\n[3/5] LLM 分类（采样 {len(llm_prs)} 个）...")
        categories = await classifier.classify(llm_prs)
        if categories:
            cat_counts: dict[str, int] = {}
            for c in categories:
                cat_counts[c.category] = cat_counts.get(c.category, 0) + 1
            stats.category_counts = cat_counts
            print(f"  📂 类别: {cat_counts}")

        print(f"\n[4/5] LLM 拒绝原因分析 ...")
        rejected_llm = [p for p in llm_prs if not p.merged and p.state == "closed"]
        rejection_reasons = await classifier.analyze_rejections(rejected_llm)
        if rejection_reasons:
            print(f"  ❌ 分析了 {len(rejection_reasons)} 个被拒绝的 PR")

        settled_llm_set = [p for p in llm_prs if p.merged or p.state == "closed"]
        cross_cat_merge_cooked = stats_analyzer.cross_category_merge(settled_llm_set, categories)
        cross_cat_reject = _cross_category_rejection(categories, rejection_reasons)

        print(f"\n[5/5] LLM 规律发现 ...")
        patterns = await classifier.discover_patterns(
            stats, categories, rejection_reasons,
            cross_category_merge=cross_cat_merge_cooked,
            cross_category_reject=cross_cat_reject,
        )
        if patterns:
            for i, p in enumerate(patterns, 1):
                print(f"  💡 {i}. {p}")
    else:
        print(f"\n[3-5/5] 跳过 LLM 分析（stats-only 模式）")

    result = RepoAnalysisResult(
        repo_name=repo_name,
        stats=stats,
        categories=categories,
        rejection_reasons=rejection_reasons,
        llm_patterns=patterns,
        cross_category_merge=cross_cat_merge_cooked,
        cross_category_reject=cross_cat_reject,
    )
    report_path = reporter.save_repo_report(result)
    print(f"\n  📄 报告: {report_path}")
    return result


def _cross_category_rejection(categories: list, rejection_reasons: list) -> list[dict]:
    cat_map: dict[int, str] = {c.pr_number: c.category for c in categories}
    buckets: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rejection_reasons:
        cat = cat_map.get(r.pr_number, "unclassified")
        buckets[cat][r.reason] += 1

    result = []
    for cat, reasons in sorted(buckets.items(), key=lambda x: -sum(x[1].values())):
        result.append({
            "category": cat,
            "total_rejected": sum(reasons.values()),
            "details": ", ".join(
                f"{reason}({cnt})" for reason, cnt in
                sorted(reasons.items(), key=lambda x: -x[1])
            ),
        })
    return result


def _parse_repo_args(raw_urls: list[str]) -> list[str]:
    """解析命令行输入的仓库 URL，过滤出有效的 GitHub 地址。"""
    valid: list[str] = []
    for url in raw_urls:
        url = url.strip().rstrip("/")
        # 支持几种常见格式
        # https://github.com/owner/repo
        # github.com/owner/repo
        # owner/repo
        match = re.match(
            r"(?:https?://)?github\.com/([a-zA-Z0-9._-]+)/([a-zA-Z0-9._-]+)/?$",
            url,
        )
        if match:
            owner, repo = match.groups()
            valid.append(f"https://github.com/{owner}/{repo}")
        else:
            print(f"  [WARN] 无法解析仓库地址，将跳过: {url}")
    return valid


async def main(repos: list[str] | None = None, stats_only: bool = False) -> None:
    if repos is None:
        repos = list(REPO_LIST)
    t0 = time.time()

    issues = config.validate()
    if issues:
        print("⚠️ 配置问题:")
        for issue in issues:
            print(f"  - {issue}")
        if any("GITHUB_TOKEN" in i for i in issues):
            print("请确保 .env 中配置了 GITHUB_TOKEN")
            return

    total_limit = len(repos) * config.MAX_FETCH
    mode_label = "[stats-only, 无 LLM 费用]" if stats_only else f"模型: {config.LLM_MODEL}"
    print(f"🔧 PR Analyzer 启动")
    print(f"   仓库数: {len(repos)} | 统计上限: {config.MAX_FETCH}/仓库 | "
          f"LLM 采样: {config.LLM_SAMPLE}/仓库")
    print(f"   总 PR 上限: ~{total_limit} | {mode_label}")
    print(f"   仓库: {', '.join(r.split('/')[-1] for r in repos)}")

    gh_client = GitHubClient(token=config.GITHUB_TOKEN)
    store = SQLiteStore(db_path=config.DB_PATH)

    fetcher = PRFetcher(client=gh_client, store=store)
    stats_analyzer = StatsAnalyzer()
    classifier: PRClassifier | None = None
    if not stats_only:
        llm_client = AsyncOpenAIClient(model=config.LLM_MODEL)
        classifier = PRClassifier(llm=llm_client)
    reporter = Reporter(output_dir=config.OUTPUT_DIR)

    results: list[RepoAnalysisResult] = []
    try:
        for repo_url in repos:
            result = await analyze_repo(
                repo_url, fetcher, gh_client, stats_analyzer, classifier, reporter,
                stats_only=stats_only,
            )
            results.append(result)
    finally:
        await gh_client.close()

    if len(results) >= 2:
        print(f"\n{'=' * 60}")
        print(f"📊 跨仓库对比报告 ...")
        cross_path = reporter.save_cross_report(results)
        print(f"  📄 跨仓库报告: {cross_path}")

    if stats_only:
        elapsed = time.time() - t0
        print(f"\n{'=' * 60}")
        print(f"✅ 完成 | 耗时: {elapsed:.0f}s | 模式: stats-only (无 LLM)")
        print(f"   报告目录: {config.OUTPUT_DIR}")
    else:
        usage = llm_client.stats
        elapsed = time.time() - t0
        print(f"\n{'=' * 60}")
        print(f"✅ 完成 | 耗时: {elapsed:.0f}s | LLM 调用: {usage['total_calls']} 次 | "
              f"Token: {usage['total_tokens']}")
        print(f"   报告目录: {config.OUTPUT_DIR}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="PR Analyzer —— GitHub 仓库 Pull Request 分析工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  python -m src.main                              # 分析默认仓库\n"
            "  python -m src.main https://github.com/A/B       # 分析单个仓库\n"
            "  python -m src.main A/B https://github.com/C/D    # 分析多个仓库\n"
            "  python -m src.main --stats-only                  # 仅统计，不调用 LLM\n"
        ),
    )
    parser.add_argument(
        "repos", nargs="*",
        help="要分析的 GitHub 仓库地址。留空则使用默认列表。"
             "支持格式: https://github.com/owner/repo 或 owner/repo",
    )
    parser.add_argument(
        "--stats-only", action="store_true",
        help="仅运行统计阶段（不调用 LLM），零 API 费用",
    )
    args = parser.parse_args()

    if args.repos:
        repos = _parse_repo_args(args.repos)
        if not repos:
            print("⚠️ 没有提供有效的仓库地址，使用默认仓库列表。")
            repos = list(REPO_LIST)
    else:
        repos = None  # main() 内部使用默认列表

    asyncio.run(main(repos, stats_only=args.stats_only or config.STATS_ONLY))