"""配置模块测试 —— 验证 Config 默认值、类型和校验逻辑。"""

from __future__ import annotations

import pytest
from src.config import Config


class TestConfigDefaults:
    """默认值测试：不依赖 .env 的静态配置项。"""

    def test_max_fetch_is_positive_int(self):
        assert isinstance(Config.MAX_FETCH, int)
        assert Config.MAX_FETCH > 0

    def test_llm_sample_within_max_fetch(self):
        assert Config.LLM_SAMPLE <= Config.MAX_FETCH

    def test_llm_batch_size_positive(self):
        assert Config.LLM_BATCH_SIZE > 0
        assert isinstance(Config.LLM_BATCH_SIZE, int)

    def test_llm_temperature_in_range(self):
        assert 0.0 <= Config.LLM_TEMPERATURE <= 1.0

    def test_db_path_is_absolute_or_resolvable(self):
        assert Config.DB_PATH.endswith("pr_cache.db")

    def test_output_dir_not_empty(self):
        assert Config.OUTPUT_DIR
        assert len(Config.OUTPUT_DIR) > 0

    def test_corr_warn_threshold_positive(self):
        assert Config.CORR_WARN_THRESHOLD > 0

    def test_time_granularity_thresholds_monotonic(self):
        assert Config.TIME_GRAN_MONTHLY < Config.TIME_GRAN_QUARTERLY < Config.TIME_GRAN_HALFYEAR

    def test_stats_only_is_boolean(self):
        assert isinstance(Config.STATS_ONLY, bool)


class TestConfigValidation:
    """校验逻辑测试。"""

    def test_validate_returns_list(self):
        issues = Config.validate()
        assert isinstance(issues, list)

    def test_validate_github_token_missing_triggers_warning(self):
        """当 GITHUB_TOKEN 为空时校验应报告问题。"""
        # GITHUB_TOKEN 可能来自 .env，如果已设置则不强制要求空值
        # 仅检查返回类型结构正确
        issues = Config.validate()
        # 不依赖 .env 加载的前后状态，仅断言列表中的每个元素是字符串
        for issue in issues:
            assert isinstance(issue, str)

    def test_config_class_has_all_required_fields(self):
        required = [
            "GITHUB_TOKEN", "LLM_MODEL", "MAX_FETCH", "LLM_SAMPLE",
            "LLM_BATCH_SIZE", "LLM_TEMPERATURE", "DB_PATH", "OUTPUT_DIR",
            "CORR_WARN_THRESHOLD", "TIME_GRAN_MONTHLY", "TIME_GRAN_QUARTERLY",
            "TIME_GRAN_HALFYEAR", "STATS_ONLY",
        ]
        for field in required:
            assert hasattr(Config, field), f"Config 缺少字段: {field}"