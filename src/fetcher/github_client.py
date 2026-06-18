from __future__ import annotations

import asyncio
import httpx


class RateLimitError(Exception):
    pass


class GitHubClient:
    """异步 GitHub REST API 客户端，带令牌桶限流。"""

    BASE = "https://api.github.com"

    def __init__(self, token: str):
        self._client = httpx.AsyncClient(
            base_url=self.BASE,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "pr-analyzer",
            },
            timeout=30,
        )
        self._rate_limit_remaining = 5000
        self._rate_limit_reset = 0.0

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs) -> dict | list[dict]:
        """发送请求并处理速率限制。"""
        await self._wait_if_needed()

        resp = await self._client.request(method, path, **kwargs)
        self._update_rate_limit(resp)

        if resp.status_code == 403 and self._rate_limit_remaining == 0:
            wait = max(self._rate_limit_reset - asyncio.get_event_loop().time(), 0)
            raise RateLimitError(f"API 速率限制，需等待 {wait:.0f}s")
        if resp.status_code == 404:
            raise ValueError(f"资源不存在: {path}")
        if resp.status_code == 401:
            raise ValueError("GitHub Token 无效")
        resp.raise_for_status()
        return resp.json()

    def _update_rate_limit(self, resp: httpx.Response) -> None:
        remaining = resp.headers.get("X-RateLimit-Remaining")
        reset_at = resp.headers.get("X-RateLimit-Reset")
        if remaining is not None:
            self._rate_limit_remaining = int(remaining)
        if reset_at is not None:
            self._rate_limit_reset = float(reset_at)

    async def _wait_if_needed(self) -> None:
        if self._rate_limit_remaining <= 10:
            wait = max(self._rate_limit_reset - asyncio.get_event_loop().time(), 0) + 2
            if wait > 0:
                print(f"  ⏳ 速率限制，等待 {wait:.0f}s ...")
                await asyncio.sleep(wait)

    # ── PR 相关 API ──────────────────────────────────────

    async def list_pulls(
        self, owner: str, repo: str, state: str = "all",
        sort: str = "updated", direction: str = "desc",
        per_page: int = 100, page: int = 1,
    ) -> list[dict]:
        """列出仓库 PR 列表。"""
        return await self._request(
            "GET",
            f"/repos/{owner}/{repo}/pulls",
            params={
                "state": state, "sort": sort, "direction": direction,
                "per_page": per_page, "page": page,
            },
        )

    async def get_pull(self, owner: str, repo: str, pr_number: int) -> dict:
        """获取单个 PR 详情（含 additions/deletions/changed_files）。"""
        return await self._request("GET", f"/repos/{owner}/{repo}/pulls/{pr_number}")

    async def list_pr_reviews(
        self, owner: str, repo: str, pr_number: int,
    ) -> list[dict]:
        """获取 PR 的审查记录。"""
        return await self._request(
            "GET", f"/repos/{owner}/{repo}/pulls/{pr_number}/reviews",
        )
