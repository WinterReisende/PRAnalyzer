# ── PR Analyzer Docker 镜像 ──────────────────────────────────
# 构建:  docker build -t pr-analyzer .
# 运行:  docker run --rm -e GITHUB_TOKEN=xxx pr-analyzer owner/repo
# 测试:  docker run --rm --entrypoint python pr-analyzer -m pytest tests/ -v
# stats-only: docker run --rm -e GITHUB_TOKEN=xxx -e STATS_ONLY=1 pr-analyzer owner/repo

FROM docker.m.daocloud.io/library/python:3.11-slim

WORKDIR /app

# 配置 pip 国内镜像源
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple

# 安装依赖（利用 Docker 层缓存）
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 安装测试依赖（pytest 及其插件）
RUN pip install --no-cache-dir pytest pytest-asyncio pytest-cov

# 复制源码
COPY src/ ./src/

# 复制测试代码 —— 测试与工具一起打包，保证不可变性
COPY tests/ ./tests/

# 创建输出和缓存目录
RUN mkdir -p /app/data /app/output

# 默认入口：运行 PR Analyzer
ENTRYPOINT ["python", "-m", "src.main"]

# 默认参数：stats-only（安全默认值，不消耗 API 费用）
CMD ["--stats-only"]