---
name: index/enhance
description: Deepen the index of the corpus named in the settings on one topic - find the files of its checked-out git sources on the topic that have no entry, agree with the person which to add, and add them as pending entries for the scans that follow. Writes index.yaml through corpus_apply only.
inputs:
  topic: what to deepen, in the person's words
  sources: which sources to search, by id, or `all`
outputs:
  added_ids: {type: array, items: {type: string}}
  searched: {type: array, items: {type: string}}
  skipped_paths: {type: array, items: {type: string}}
exits: [added, nothing-found, declined, failed]
allowed-tools: [shell__run, files__read_text_file, unindexed_files, corpus_apply]
context: none
---
# Enhance

Adds entries for files of the corpus's sources that the index has none for, on a topic the person names. It writes each as a pending entry - its id, source and path; `corpus_apply` fills in the rest as stale, "Pending re-scan" - and the scans that run after this node read the files and write their titles, summaries and fields. It never adds a file that has an entry, or one in a section `build.skip_sections` leaves out: `unindexed_files` sorts them. Never write `index.yaml` any other way.

Corpus: {{settings.CORPUS_PATH}}.
Topic: {{input.topic}}.
Sources to search: {{input.sources}}.

A shell command's result has an exit code. A command went well when its exit code is 0; `grep` ends 1 when it finds nothing, which is not a failure.

## Phase 1: What to look for
Outputs: the topic, and the sources to search.

1. If "Topic" reads "not given", ASK "What would you like more depth on?" and take the answer as the topic.
2. CALL `files__read_text_file` with the path `{{settings.CORPUS_PATH}}/config.yaml`. If it returns an error, EXIT `failed` with output `reason` set to the error.
3. The sources to search are the `git` sources of `config.yaml` that "Sources to search" names, or all of them when it is `all` or reads "not given". Other kinds of source are not searched. If none is left, EXIT `failed` with output `reason` set to "none of the sources to search is a git source". `searched` is their ids.

## Phase 2: Find
Outputs: the files without an entry, `skipped_paths`.

4. For each source to search, its documents are under `{{settings.CORPUS_PATH}}/.source/<id>/<docs_root>`, or `{{settings.CORPUS_PATH}}/.source/<id>` when its `docs_root` is `.` or empty. CALL `shell__run` with the command `cd <that directory> && timeout 120 grep -ril --include='*.md' <terms> .`, where `<terms>` is one `-e '<term>'` for each of two to four words or phrases that say the topic. Each path it prints, without its leading `./`, is a path of that source. If the directory does not exist, add nothing for that source.
5. For each source with paths, CALL `unindexed_files` with `source` its id and `paths` those paths. Keep its `new` as the files without an entry, and add each of its `skipped`, as `<id>:<path>`, to `skipped_paths`.
6. If no source has a new file, EXIT `nothing-found` with outputs `added_ids` empty, `searched`, `skipped_paths`, and `reason` "Every file on '<topic>' is already in the index".

## Phase 3: Agree and add
Outputs: `added_ids`.

7. ASK "These files on <topic> have no entry:", then one line for each new file, `<n>. <path>` (with `<id>:` before it when more than one source was searched), then "Which should I add?". The answer names them by number or path, says all, or says none. If it names none, EXIT `declined` with outputs `added_ids` empty, `searched`, `skipped_paths`, and `reason` "The person chose none of the files".
8. CALL `corpus_apply` with `operations`: for each file chosen, in the order of the list, `{op: create, collection: index.entries, key: "<id>:<path>", values: {source: <id>, path: <path>}}`. If it returns `ok` false, EXIT `failed` with output `reason` set to its `reason`.
9. EXIT `added` with outputs `added_ids` the keys created, `searched` and `skipped_paths`.

## Errors

| Error | Behaviour |
|-------|-----------|
| `config.yaml` cannot be read (step 2) | EXIT `failed` with the error. |
| No git source to search (step 3) | EXIT `failed`. |
| Every file found has an entry or is skipped (step 6) | EXIT `nothing-found`; nothing is written. |
| `corpus_apply` refuses (step 8) | EXIT `failed` with its reason; nothing was written. |
