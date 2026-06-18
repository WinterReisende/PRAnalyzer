import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")


class Config:
    GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "deepseek-v4-flash")

    # 全量统计：每个仓库最多拉取的 PR 详情数（不设上限则尽力拉全量）
    MAX_FETCH: int = 200
    # LLM 分析：从全量 PR 中采样的数量
    LLM_SAMPLE: int = 60
    # LLM 分类每批提交数
    LLM_BATCH_SIZE: int = 20
    LLM_TEMPERATURE: float = 0.3

    DB_PATH: str = str(Path(__file__).parent.parent / "data" / "pr_cache.db")
    OUTPUT_DIR: str = str(Path(__file__).parent.parent / "output")

    # 仅运行统计阶段（跳过 LLM），不消耗 API 费用
    STATS_ONLY: bool = os.getenv("STATS_ONLY", "").lower() in ("1", "true", "yes")

    # 相关性小样本警告阈值
    CORR_WARN_THRESHOLD: int = 10
    # 自适应时间粒度：月数阈值
    TIME_GRAN_MONTHLY: int = 18     # ≤18 月 → 按月
    TIME_GRAN_QUARTERLY: int = 48   # ≤48 月 → 按季度
    TIME_GRAN_HALFYEAR: int = 96    # ≤96 月 → 按半年，否则按年

    @classmethod
    def validate(cls) -> list[str]:
        issues = []
        if not cls.GITHUB_TOKEN:
            issues.append("GITHUB_TOKEN 未设置，请在 .env 中配置")
        if not os.getenv("DEEPSEEK_API_KEY"):
            issues.append("DEEPSEEK_API_KEY 未设置，请在 .env 中配置")
        return issues


config = Config()
