from __future__ import annotations

import asyncio
from datetime import datetime

from .github_client import GitHubClient, RateLimitError
from ..config import config
from ..models.schemas import PullRequestData
from ..storage.sqlite_store import SQLiteStore


def parse_repo_url(url: str) -> tuple[str, str]:
    parts = url.rstrip("/").split("/")
    if len(parts) < 2:
        raise ValueError(f"无效的仓库 URL: {url}")
    return parts[-2], parts[-1]


def _parse_github_datetime(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        return datetime.strptime(val, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return datetime.fromisoformat(val.replace("Z", "+00:00")).replace(tzinfo=None)


def _raw_to_pr(raw: dict, repo_name: str) -> PullRequestData:
    labels_raw = raw.get("labels", [])
    if isinstance(labels_raw, list):
        label_names = [lb["name"] for lb in labels_raw if isinstance(lb, dict)]
    else:
        label_names = []

    return PullRequestData(
        repo_name=repo_name,
        pr_number=raw["number"],
        title=raw.get("title", ""),
        body=raw.get("body"),
        author=raw.get("user", {}).get("login", "unknown") if raw.get("user") else "unknown",
        state=raw.get("state", "closed"),
        merged=raw.get("merged") or False,
        created_at=_parse_github_datetime(raw.get("created_at")) or datetime.min,
        merged_at=_parse_github_datetime(raw.get("merged_at")),
        closed_at=_parse_github_datetime(raw.get("closed_at")),
        additions=raw.get("additions", 0),
        deletions=raw.get("deletions", 0),
        changed_files=raw.get("changed_files", 0),
        commits=raw.get("commits", 0),
        labels=label_names,
        review_comments=raw.get("review_comments", 0),
        comments=raw.get("comments", 0),
    )


class PRFetcher:
    """两阶段 PR 采集器：
    - fetch_all(): 拉取全量 PR（含详情），用于统计分析
    - 调用方自行从返回结果中采样 PR_LIMIT 个用于 LLM 分析
    """

    def __init__(self, client: GitHubClient, store: SQLiteStore):
        self._client = client
        self._store = store
        self._sem = asyncio.Semaphore(6)

    async def fetch_all(self, repo_url: str) -> list[PullRequestData]:
        """拉取仓库的全部 PR（上限 MAX_FETCH），含详情。"""
        owner, repo = parse_repo_url(repo_url)
        repo_name = f"{owner}/{repo}"

        cached = self._store.get_prs(repo_name)
        if len(cached) >= config.MAX_FETCH * 0.8:
            print(f"  📦 缓存命中: {len(cached)} 个 PR，跳过拉取")
            return cached

        if cached:
            print(f"  📦 缓存 {len(cached)} 个，继续增量拉取 ...")
        else:
            print(f"  🔍 全量拉取 {repo_name} 的 PR ...")

        # Phase 1: 翻页获取 PR 列表（含基本字段）
        all_summaries: list[dict] = []
        seen_numbers: set[int] = {p.pr_number for p in cached}

        for page in range(1, 200):  # 最多 200 页 × 100 = 20000 个 PR
            try:
                batch = await self._client.list_pulls(
                    owner, repo, state="all", sort="created",
                    direction="desc", page=page,
                )
            except RateLimitError as e:
                print(f"  ⚠️ {e}")
                break
            if not batch:
                break
            new_items = [s for s in batch if s["number"] not in seen_numbers]
            if not new_items:
                break
            all_summaries.extend(new_items)
            seen_numbers.update(s["number"] for s in new_items)

            if (len(all_summaries) + len(cached)) >= config.MAX_FETCH:
                print(f"  ⛔ 已达上限 {config.MAX_FETCH}，停止翻页 (第 {page} 页)")
                break

            if page % 5 == 0:
                print(f"  📄 已翻 {page} 页，累计 {len(all_summaries) + len(cached)} 个 PR")

            await asyncio.sleep(0.3)

        if not all_summaries and cached:
            return cached
        if not all_summaries:
            print(f"  ⚠️ {repo_name} 没有找到 PR")
            return cached

        total = len(all_summaries)
        print(f"  📥 获取 {total} 个 PR 详情（{config.MAX_FETCH - len(cached)} 剩余配额）...")

        # Phase 2: 并发获取每个 PR 的详情
        details: list[dict | None] = [None] * total

        async def fetch_one(idx: int, s: dict) -> None:
            async with self._sem:
                for attempt in range(3):
                    try:
                        details[idx] = await self._client.get_pull(owner, repo, s["number"])
                        return
                    except RateLimitError:
                        await asyncio.sleep(10 * (attempt + 1))
                    except Exception:
                        await asyncio.sleep(3 * (attempt + 1))
                # 兜底：用列表数据
                details[idx] = s

        # 分批并发（每批 30 个），避免压垮 API
        BATCH_SIZE = 30
        for start in range(0, total, BATCH_SIZE):
            end = min(start + BATCH_SIZE, total)
            batch = all_summaries[start:end]
            tasks = [asyncio.create_task(fetch_one(start + i, s)) for i, s in enumerate(batch)]
            await asyncio.gather(*tasks, return_exceptions=True)
            if end % 90 == 0 or end == total:
                print(f"  ⏳ 详情进度: {end}/{total}")
            await asyncio.sleep(0.2)

        for i, d in enumerate(details):
            if d is None:
                details[i] = all_summaries[i]

        new_prs = [_raw_to_pr(d, repo_name) for d in details if d is not None]
        if cached:
            new_prs = [p for p in new_prs if p.pr_number not in {cp.pr_number for cp in cached}]

        self._store.upsert_prs(new_prs)
        all_cached = self._store.get_prs(repo_name)
        print(f"  ✅ 共 {len(all_cached)} 个 PR（新增 {len(new_prs)}，已缓存）")
        return all_cached

    def sample_for_llm(self, all_prs: list[PullRequestData]) -> list[PullRequestData]:
        """从全量 PR 中分层采样，用于 LLM 分析。优先已结算 PR。"""
        limit = config.LLM_SAMPLE
        merged = [p for p in all_prs if p.merged]
        closed_not_merged = [p for p in all_prs if p.state == "closed" and not p.merged]
        open_prs = [p for p in all_prs if p.state == "open"]

        # 按比例采样：60% 已合并 + 25% 已拒绝 + 15% 开放
        n_merged = min(int(limit * 0.6), len(merged))
        n_closed = min(int(limit * 0.25), len(closed_not_merged))
        n_open = min(limit - n_merged - n_closed, len(open_prs))
        # 如果已结算不够，用开放补足
        if n_merged + n_closed < limit * 0.85:
            n_open = min(limit - n_merged - n_closed, len(open_prs))

        sample = []
        sample.extend(merged[:n_merged])
        sample.extend(closed_not_merged[:n_closed])
        sample.extend(open_prs[:n_open])

        # 按 pr_number 降序排列（新的在前）
        sample.sort(key=lambda p: p.pr_number, reverse=True)
        return sample