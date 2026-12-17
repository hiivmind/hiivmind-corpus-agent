# syntax=docker/dockerfile:1
# The scheduled corpus maintenance image: agent-core, hiivmind-corpus-lib and this instance, with the runner as its entry
# point (deploy/run_pass.py). Its contract (mounts, variables, flags, exit codes) is deploy/README.md.
#
# The build context is this repository; the two siblings come in as named build contexts, placed beside it under /src
# so that pyproject.toml's path sources resolve as they do in a checkout:
#   docker build -f deploy/Dockerfile \
#     --build-context agent-core=https://github.com/hiivmind/hiivmind-agent-core.git#develop \
#     --build-context corpus-lib=https://github.com/hiivmind/hiivmind-corpus-lib.git#develop \
#     -t corpus-agent:local .

FROM node:24-bookworm-slim AS node

FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.11.7 /uv /usr/local/bin/uv
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

# git for the corpora and their sources; gh for clones, pull requests and issues, from GitHub's own apt repository.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /usr/share/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends gh \
 && rm -rf /var/lib/apt/lists/*

COPY --from=agent-core . /src/hiivmind-agent-core
COPY --from=corpus-lib . /src/hiivmind-corpus-lib
COPY . /src/hiivmind-corpus-agent
WORKDIR /src/hiivmind-corpus-agent

# One environment, from the instance's pyproject.toml: `uv sync` honours its [tool.uv.sources] and
# override-dependencies, which `uv pip install` does not. The hatch-only rule is for development environments (owner).
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN uv sync --no-dev --extra openai --extra deploy \
 && rm -rf /root/.cache/uv
ENV PATH=/opt/venv/bin:$PATH

# The filesystem tool server, in the instance's own node_modules: the servers start in the instance's directory, where
# `npx -y @modelcontextprotocol/server-filesystem` finds it without touching npm's cache, which a read-only root forbids.
RUN npm install --no-save --no-fund --no-audit @modelcontextprotocol/server-filesystem@2.4.3 \
 && rm -rf /root/.npm

# The embedding model the corpus library loads with local_files_only: embeddings/embed never downloads it.
ENV FASTEMBED_CACHE_PATH=/opt/fastembed
RUN python -c "from fastembed import TextEmbedding; from hiivmind_corpus_lib.embeddings import MODEL_NAME; TextEmbedding(model_name=MODEL_NAME)" \
 && python -c "from hiivmind_corpus_lib.embeddings import MODEL_FILE, cached_file; assert cached_file(MODEL_FILE)" \
 && chmod -R a+rX /opt/fastembed

# The agent: uid 1000, owning nothing but its home and /state. An empty named volume takes /state's ownership on its
# first mount; a bind mount must already belong to uid 1000.
RUN groupadd --gid 1000 agent \
 && useradd --uid 1000 --gid 1000 --home-dir /home/agent --create-home --shell /usr/sbin/nologin agent \
 && mkdir /state /config \
 && chown agent:agent /state /config
USER agent

# At run time the root is read-only, with tmpfs at /tmp and the home: npm and gh keep their state in /tmp, npm never
# fetches, and the sign-in store is mounted at /config/mountainash.
ENV HOME=/home/agent \
    XDG_CONFIG_HOME=/config \
    GH_CONFIG_DIR=/tmp/gh \
    GH_NO_UPDATE_NOTIFIER=1 \
    NPM_CONFIG_CACHE=/tmp/npm-cache \
    NPM_CONFIG_OFFLINE=true \
    NPM_CONFIG_UPDATE_NOTIFIER=false \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "-m", "deploy.run_pass"]
