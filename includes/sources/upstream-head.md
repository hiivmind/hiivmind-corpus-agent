   Find the head of each git source's upstream, from `config.yaml`. A source that is not `git` has no observation. The list of the observations, in the order of `config.yaml`, is `observed`.
   FOR EACH source IN the sources of `config.yaml` whose `type` is `git`, in its order: do a and b.
   a. CALL `shell__run` with the command `git ls-remote <repo_url> refs/heads/<branch>`, `<branch>` being the source's `branch`, or `main` when it has none. The head is read from STDOUT only, never from stderr.
   b. Make the source's observation from the result of a:
      - IF the exit code of a is 0 and STDOUT of a is empty: the observation is `{"id": <id>, "error": "git ls-remote <repo_url> refs/heads/<branch> failed: no such branch"}`, or with the text stderr printed in place of `no such branch` when it printed any.
      - IF the exit code of a is 0: STDOUT holds a line ending `refs/heads/<branch>`, and the observation is `{"id": <id>, "head": <the first field of that line, the commit>}`.
      - OTHERWISE (any other exit code, a timeout's -1 included): the observation is `{"id": <id>, "error": "git ls-remote <repo_url> refs/heads/<branch> failed: <what it printed>"}`.
