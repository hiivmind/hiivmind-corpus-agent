---
name: sources/checkout
description: Check out each git source of the corpus named in the settings at the commit its index was built at, so that the scans can read the files. Changes no index file.
outputs:
  checkouts:
    type: array
    description: one item for each source of config.yaml, in its order
    items:
      type: object
      required: [id, status]
      properties:
        id: {type: string}
        status: {enum: [checked-out, failed]}
        error: {type: string}
  checkout_errors: {type: array, items: {type: string}}
exits: [done, failed]
allowed-tools: [shell__run, files__read_text_file]
todo: true
context: none
---
# Check out sources

Makes the working copy of each git source match the commit the index was built at, its `last_commit_sha`. The `index/scan` node reads each file from that working copy, which git does not keep in the corpus repository, so a fresh checkout of the corpus has none. The sources are worked one after another.

Corpus: {{settings.CORPUS_PATH}}.

Build up the output `checkout_errors`, empty to begin with, and one record for each source (the output `checkouts`): `id`, `status` and, for a source that failed, `error`.

A shell command's result has an exit code. A command went well when its exit code is 0; "the command fails" below means its exit code is not 0.

The working copy of a source is `<clone>` = `{{settings.CORPUS_PATH}}/.source/<id>`, where `<id>` is the source's `id`.

A source that fails does not stop the others: its record is `status: failed` with `error` set to what went wrong, `<id>: <error>` is added to `checkout_errors`, its todo item is updated to `failed` with the error as its note, and you go on to the next source.

## Steps

1. CALL `files__read_text_file` with the path `{{settings.CORPUS_PATH}}/config.yaml`. IF the result of step 1 is an error: EXIT `failed` with output `checkout_errors` set to a list holding that error, and `checkouts` empty.
2. TODO.set one item for each source of `config.yaml`, in its order.
3. FOR EACH source IN the todo list: steps 4-5.
4. TODO.update the source to `in_progress`. Check out the commit the index was built at: `<target>` is the source's `last_commit_sha`, as `config.yaml` writes it, and there is no `<base>`. When the steps below end with the source checked out, its record is `status: checked-out`.
{{include includes/sources/git.md}}
5. The source is checked out: TODO.update it to `done`.
6. IF the status of any record is `failed`: EXIT `failed`. OTHERWISE: EXIT `done`. The outputs are `checkouts` (the records, in the order of `config.yaml`, with `error` only on a source that failed) and `checkout_errors`.
