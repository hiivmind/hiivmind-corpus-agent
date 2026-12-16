   #### Sparse Checkout

   The working copy of a source lives in `.source/<id>/`, which is gitignored and stays between runs, so the clone is paid for once and later runs fetch and compare locally.

   The clone is a sparse, blob-filtered one, as steps a to e below make it: only the files under `docs_root` are checked out, and a file's content is fetched only when it is checked out.

   A run needs at most two commits of a source: `<target>`, the one to check out, and `<base>`, when given, the one the diff compares against. Fetch each of them by itself at depth 1. Never deepen the clone or fetch its history (`--shallow-since`, `--unshallow`, a larger `--depth`): a blob-filtered fetch still brings every commit's whole tree, not only `docs_root`'s, so on a large repository the history runs to gigabytes (ClickHouse's to 20 GB, against 24 MB for two commits).

   A commit is fetched by its full sha, 40 characters. An abbreviated one names no ref the remote can serve.

   Never use the GitHub compare API (`gh api repos/<owner>/<repo>/compare/<from>...<to>`) to find the changed files. It stops at 300 files and drops the rest without saying so, so a large documentation refresh would miss files with no error or warning. Always compare locally, with `git diff` inside the clone.

   a. CALL `shell__run` with the command `test -d <clone>/.git && echo cloned || echo missing`, the path written out.
   b. IF the output of a is `missing`: CALL `shell__run` with the command `mkdir -p {{settings.CORPUS_PATH}}/.source && git clone --filter=blob:none --sparse --depth=1 --branch <branch> <repo_url> <clone>`. Then CALL `shell__run` with `git -C <clone> sparse-checkout set --skip-checks '<docs_root>'`, the directory in single quotes: `--skip-checks` lets a directory whose name has `[`, `]`, `*` or `?` in it through (atproto's is `src/app/[locale]`). When the source's `docs_root` is `.` or none, use `git -C <clone> sparse-checkout disable` instead. IF the exit code of each command is 0: go on. OTHERWISE: the source fails.
   c. IF `<base>` is given: IF `<base>` is not 40 characters: the source fails with the error "commit <base> is abbreviated: config.yaml must give the full sha". OTHERWISE: CALL `shell__run` with the command `git -C <clone> fetch --depth=1 origin <base>`. IF the exit code of c is 0: go on. OTHERWISE: the source fails with the error "commit <base> could not be fetched: <what it printed>".
   d. IF `<target>` is a commit and is not 40 characters: the source fails with the error "commit <target> is abbreviated: config.yaml must give the full sha". OTHERWISE: CALL `shell__run` with the command `git -C <clone> fetch --depth=1 origin <target>`. IF the exit code of d is 0: go on. OTHERWISE: the source fails with the error "<target> could not be fetched: <what it printed>". `FETCH_HEAD` is now `<target>`'s commit: d is the last fetch.
   e. CALL `shell__run` with `git -C <clone> checkout -q -B <branch> FETCH_HEAD`, then CALL `shell__run` with `git -C <clone> rev-parse HEAD`. IF the exit code of each command is 0: the source is now checked out, at the commit `rev-parse` printed. OTHERWISE: the source fails.
