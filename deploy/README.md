# Scheduled corpus maintenance

A container that refreshes the corpora a schedule turns on, one after another: each gets `agent-core job instance.yaml refresh` with `PUSH=true`, so upstream changes become a pull request. A corpus that fails opens an issue in its repo, labelled `corpus-maintenance`, which the next successful run closes. Each run writes JSON lines to stdout, and a trace where an OpenTelemetry endpoint is set.

| File | What it is |
|---|---|
| `run_pass.py` | the runner, the image's entry point (`python -m deploy.run_pass`) |
| `issues.py`, `tracing.py` | failure issues; the run's trace |
| `schedule.yaml` | the sample schedule: every corpus, the first four on |
| `Dockerfile` | the image, `ghcr.io/hiivmind/corpus-agent:develop` and `:<sha>`, built for each pull request and published from `develop` (`.github/workflows/publish-image.yml`) |
| `systemd/` | user units: a run each Friday at 03:00 |

## The contract

Every scheduler runs the image under this contract.

| Mount or variable | | What it is |
|---|---|---|
| `/state` | required, read-write, owned by uid 1000 | the corpora's clones (`corpora/`), the run records (`runs/`) and the run lock (`pass.lock`). An empty named volume takes the image's ownership on its first mount; a bind mount must already belong to uid 1000 |
| `/config/mountainash` | required for `CREDENTIAL=account`; read-write | the ChatGPT-plan sign-in store (below) |
| `/etc/corpus-maintenance/schedule.yaml` | required, read-only | the schedule |
| `GH_TOKEN` | required | the machine user's token (below) |
| `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL` | required | the machine user's name and email |
| `AGENT_CORE_LANGGRAPH_MODEL`, `AGENT_CORE_LANGGRAPH_CREDENTIAL` | required | the model (`provider:model`), and `account` or `env` |
| `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` | with `CREDENTIAL=env` | the provider's key |
| `OTEL_EXPORTER_OTLP_ENDPOINT` and the other `OTEL_*` | optional | traces over OTLP HTTP; `OTEL_SERVICE_NAME` defaults to `corpus-maintenance` |
| `CORPUS_TIMEOUT` | optional, default `2h` | the longest one corpus's job may run: `<n>s`, `<n>m` or `<n>h` |

**Flags:** `--user 1000:1000 --read-only --tmpfs /tmp --tmpfs /home/agent:uid=1000,gid=1000,mode=0700 --cap-drop ALL --security-opt no-new-privileges`. The home's tmpfs needs its owner: Docker's default is root's, and `gh auth setup-git` writes `~/.gitconfig` there.

**Exit codes:** 0 when every corpus succeeded, 1 when any failed, 2 when the run refused to start: another run holds the lock, `GH_TOKEN` is unset, the schedule is missing or malformed, `CORPUS_TIMEOUT` is malformed, or `gh auth setup-git` failed.

## The schedule

```yaml
corpora:
  - {settings: claudecodebook, enabled: true}    # config/claudecodebook.yaml
  - {settings: atproto,        enabled: false}
```

Corpora run in file order. A name may appear once, and `enabled` is `true` or `false`; anything else refuses the run. To turn a corpus on, set `enabled: true` in the deployment's copy and protect its repo's `main` (below); the next run includes it, with no rebuild. A corpus with no settings file in the image counts as failed, with no issue.

The six data corpora (polars, ibis, narwhals, substrait, datafusion, dlt) share the `hiivmind-corpus-data` clone; one run at a time keeps them apart. Before each job the runner puts the corpus's clone on its base branch, removes git lock files and untracked files, and keeps ignored ones (`.source`).

## What a run writes

One JSON object per stdout line, each with `ts`, `event` and `pass_id`:

| `event` | Its fields |
|---|---|
| `pass_started` | `corpora`, the names that are on |
| `pass_refused` | `reason` |
| `corpus_started` | `settings` |
| `corpus_ended` | `settings`, `result` (`succeeded` or `failed`), `exit`, `end_state`, `run_id`, `duration_ms`, `model_calls`, `tokens_sent`, `cache_read`, `error_facts`, `pr_url`, `issue` (`opened`, `commented`, `closed`, `none` or `failed`) |
| `issue_failed` | `settings`, `action`, `reason` |
| `pass_ended` | `succeeded`, `failed`, `duration_ms` |
| `message` | `level`, `text`: traces that could not be exported |

A corpus succeeded only when its job exited 0, ended `done`, and left every `*_errors` and `*_failures` fact empty. A job's own output is in `/state/runs/<run id>/output.log`, beside its `record.json`; no line, span or issue copies it.

With an endpoint set, each run is one trace: a root span `pass` and a child `refresh <settings>` per corpus, carrying the `corpus_ended` fields as `corpus.*`. Each job gets its corpus span's `TRACEPARENT`.

## The machine user and branch protection

The token belongs to a GitHub account that is not an admin, so nothing it does reaches a corpus's `main` except through a pull request someone else approves.

1. Create the account, and give it write access to each repo of a corpus the schedule turns on.
2. As that account, create a fine-grained token, for those repos only: contents, pull requests and issues, read and write. It is the deployment's `GH_TOKEN`.
3. On each of those repos, protect `main`: require a pull request with at least 1 approval. Check:

   ```bash
   gh api repos/hiivmind/<repo>/branches/main/protection --jq .required_pull_request_reviews.required_approving_review_count
   ```

The runner does not check protection.

## The sign-in (`CREDENTIAL=account`)

The ChatGPT-plan sign-in is made outside the container: its callback server listens on `127.0.0.1`.

- **Here:** mount `~/.config/mountainash`, where `hatch run mountainash-auth-openai sign-in --application hiivmind-agent-core` keeps it. The host's runs and the container share one store and its locks.
- **Elsewhere:** sign in once, on a machine with a browser, into a fresh directory:

  ```bash
  XDG_CONFIG_HOME=<dir> mountainash-auth-openai sign-in --application hiivmind-agent-core
  ```

  Copy `<dir>/mountainash` to the deployment, `chown -R 1000:1000` it, and keep its modes: the directories closed to others, the files 0600. Use it nowhere else: two hosts must not share a refresh token.

With `CREDENTIAL=env`, mount nothing and give the provider's key instead.

## Here: systemd user units

```bash
mkdir -p ~/.config/corpus-maintenance ~/.config/systemd/user
cp deploy/schedule.yaml ~/.config/corpus-maintenance/schedule.yaml
install -m 0600 /dev/null ~/.config/corpus-maintenance/env    # then fill it: the contract's variables (below)
cp deploy/systemd/corpus-maintenance.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
loginctl show-user "$USER" -p Linger                           # Linger=no: the timer runs only while you are logged in
loginctl enable-linger "$USER"                                 # so it runs logged out, and catches up at boot
systemctl --user start corpus-maintenance.service              # one run now
journalctl --user -u corpus-maintenance -o cat                 # its JSON lines
systemctl --user enable --now corpus-maintenance.timer         # then every Friday at 03:00
systemctl --user list-timers corpus-maintenance.timer
```

The service hands `env` to the container whole (`docker run --env-file`), so any `OTEL_*` setting reaches the exporter. Docker reads it as `KEY=value` lines: no quotes (they would be part of the value), no `export`, `#` only at a line's start. The state lives in the `corpus-maintenance-state` volume. The service pulls `ghcr.io/hiivmind/corpus-agent:develop` before each run.

## Elsewhere

Run the image under the contract from any scheduler (a cron job, a Kubernetes CronJob, a scheduled machine), with a persistent volume at `/state`. A first run on an empty volume clones each corpus's repo; later runs reuse the clones. Build it yourself with:

```bash
docker build -f deploy/Dockerfile \
  --build-context agent-core=https://github.com/hiivmind/hiivmind-agent-core.git#develop \
  --build-context corpus-lib=https://github.com/hiivmind/hiivmind-corpus-lib.git#develop \
  -t corpus-agent:local .
```
