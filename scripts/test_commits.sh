#!/bin/bash
# ════════════════════════════════════════════════════════════════
# 批量 commit 测试脚本
# 用法:
#   ./scripts/test_commits.sh                    # 测试最近 3 个 commit
#   ./scripts/test_commits.sh 5                  # 测试最近 5 个 commit
#   ./scripts/test_commits.sh --all              # 测试所有 commit
#   ./scripts/test_commits.sh HEAD~3..HEAD       # 测试指定范围
#
# 前置条件: GITHUB_TOKEN 环境变量已设置
# ════════════════════════════════════════════════════════════════

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# ── 参数解析 ──────────────────────────────────────────────────
N_COMMITS=3
COMMITS=""

if [ $# -eq 0 ]; then
    N_COMMITS=3
elif [ "$1" = "--all" ]; then
    N_COMMITS=999
else
    N_COMMITS=$1
fi

# ── 前置检查 ──────────────────────────────────────────────────
if [ -z "${GITHUB_TOKEN:-}" ]; then
    echo -e "${RED}[ERROR] GITHUB_TOKEN 环境变量未设置${NC}"
    echo "请先设置: export GITHUB_TOKEN=ghp_xxxx"
    exit 1
fi

echo -e "${GREEN}═══ PR Analyzer Commit 回归测试 ═══${NC}"
echo "测试范围: 最近 $N_COMMITS 个 commit"
echo "测试模式: stats-only (不调用 LLM，零费用)"
echo ""

# ── 获取 commit 列表 ─────────────────────────────────────────
COMMITS=$(git log --oneline -"$N_COMMITS" | cut -d' ' -f1)
COMMIT_COUNT=$(echo "$COMMITS" | wc -l)
echo -e "📋 将测试 ${YELLOW}$COMMIT_COUNT${NC} 个 commit:"
git log --oneline -"$N_COMMITS"
echo ""

# ── 保存当前分支 ─────────────────────────────────────────────
ORIGINAL_BRANCH=$(git branch --show-current)

# ── 测试结果 ──────────────────────────────────────────────────
PASSED=()
FAILED=()
declare -A RESULTS_SUMMARY

cleanup() {
    echo ""
    echo -e "${YELLOW}↩ 恢复到原始分支: $ORIGINAL_BRANCH${NC}"
    git checkout "$ORIGINAL_BRANCH" 2>/dev/null || true
}
trap cleanup EXIT

# ── 逐 commit 测试 ────────────────────────────────────────────
for commit in $COMMITS; do
    COMMIT_MSG=$(git log -1 --format="%s" "$commit")
    echo -e "${YELLOW}────────────────────────────────────────${NC}"
    echo -e "🔨 正在测试 commit: ${GREEN}$commit${NC} — $COMMIT_MSG"
    echo ""

    # 切换到目标 commit
    if ! git checkout "$commit" 2>/dev/null; then
        echo -e "${RED}[FAIL] 无法切换到 $commit${NC}"
        FAILED+=("$commit (checkout failed)")
        continue
    fi

    # 构建 Docker 镜像
    IMAGE_TAG="pr-analyzer:test-${commit:0:8}"
    echo "  📦 构建 Docker 镜像: $IMAGE_TAG ..."
    if ! docker build -t "$IMAGE_TAG" . 2>&1 | tail -3; then
        echo -e "${RED}[FAIL] $commit — Docker 构建失败${NC}"
        FAILED+=("$commit (build failed)")
        continue
    fi

    # ── 阶段 1: 单元测试 (纯数据，无网络) ─────────────────────
    echo "  🧪 阶段 1: 纯数据单元测试 ..."
    if docker run --rm --entrypoint python "$IMAGE_TAG" -m pytest tests/ -v \
        --ignore=tests/test_integration.py \
        -k "not real_api" \
        2>&1 | tail -5; then
        echo -e "  ${GREEN}✅ 单元测试通过${NC}"
        TESTS_OK=true
    else
        echo -e "  ${RED}❌ 单元测试失败${NC}"
        TESTS_OK=false
    fi

    # ── 阶段 2: 集成冒烟测试 (需要 GitHub API) ────────────────
    echo "  🧪 阶段 2: 集成冒烟测试 ..."
    SMOKE_OUTPUT=$(mktemp)
    if docker run --rm \
        -e GITHUB_TOKEN="$GITHUB_TOKEN" \
        -e STATS_ONLY=1 \
        --entrypoint python \
        "$IMAGE_TAG" \
        -m src.main jingyaogong/minimind --stats-only \
        > "$SMOKE_OUTPUT" 2>&1; then
        echo -e "  ${GREEN}✅ 冒烟测试通过${NC}"

        # 阶段 2b: 验证输出文件
        CONTAINER_ID=$(docker create "$IMAGE_TAG")
        docker cp "$CONTAINER_ID:/app/output" /tmp/pr-output-$commit 2>/dev/null || true
        docker rm "$CONTAINER_ID" >/dev/null 2>&1 || true

        if [ -f "/tmp/pr-output-$commit/jingyaogong_minimind/analysis.json" ]; then
            echo "  📊 输出验证: analysis.json 存在"
            # 提取关键数值用于回归对比
            python3 -c "
import json
with open('/tmp/pr-output-$commit/jingyaogong_minimind/analysis.json') as f:
    d = json.load(f)
s = d['stats']
print(f'    total_prs={s[\"total_prs\"]} merge_rate={s[\"merge_rate\"]} median_add={s[\"median_additions\"]} gini={s[\"gini_coefficient\"]}')
" 2>/dev/null || echo "  ⚠️ 无法解析 analysis.json"
        fi
    else
        echo -e "  ${RED}❌ 冒烟测试失败${NC}"
        echo "  --- 输出 (最后 20 行) ---"
        tail -20 "$SMOKE_OUTPUT"
        TESTS_OK=false
    fi
    rm -f "$SMOKE_OUTPUT"

    # ── 记录结果 ──────────────────────────────────────────────
    if [ "$TESTS_OK" = true ]; then
        echo -e "${GREEN}✅ $commit 全部通过${NC}"
        PASSED+=("$commit — $COMMIT_MSG")
    else
        echo -e "${RED}❌ $commit 存在失败${NC}"
        FAILED+=("$commit — $COMMIT_MSG")
    fi
    echo ""
done

# ════════════════════════════════════════════════════════════════
#  最终报告
# ════════════════════════════════════════════════════════════════

echo -e "${GREEN}════════════════════════════════════════${NC}"
echo -e "${GREEN}  测试汇总报告${NC}"
echo -e "${GREEN}════════════════════════════════════════${NC}"

echo ""
echo -e "${GREEN}✅ 通过 (${#PASSED[@]}):${NC}"
for p in "${PASSED[@]}"; do
    echo "  - $p"
done

if [ ${#FAILED[@]} -gt 0 ]; then
    echo ""
    echo -e "${RED}❌ 失败 (${#FAILED[@]}):${NC}"
    for f in "${FAILED[@]}"; do
        echo "  - $f"
    done
    exit 1
else
    echo ""
    echo -e "${GREEN}🎉 所有 commit 测试通过！${NC}"
fi