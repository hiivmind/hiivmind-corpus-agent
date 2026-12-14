---
name: graph/assign-concepts
description: Assign existing concepts of graph.yaml to the entries just re-scanned that have none, through set_concepts, and report groups that match no concept as candidates. Writes no new concept.
inputs:
  enriched_ids: the ids of the entries just re-scanned
outputs:
  concepts_assigned: {type: integer}
  new_concept_candidates:
    type: array
    description: groups of entries that match no existing concept, for a person to look at; nothing is written to graph.yaml for them
    items:
      type: object
      required: [label, evidence]
      properties:
        label: {type: string}
        evidence: {type: array, items: {type: string}}
  concept_errors: {type: array, items: {type: string}}
exits: [done, failed]
allowed-tools: [files__read_text_file, set_concepts]
todo: true
context: none
---
# Concepts

Assigns existing concepts to the entries the `index/scan` runs have just written. It never changes an entry's `category` or `section`, and it never writes a new concept: a group of entries that match no concept is reported as a candidate for a person to look at. The concepts are written by `set_concepts`; never edit `index.yaml`.

Corpus: {{settings.CORPUS_PATH}}.
Entries: {{input.enriched_ids}}.

Build up the outputs `concept_errors` (empty to begin with), `concepts_assigned` (0 to begin with) and `new_concept_candidates` (empty to begin with), and keep `assignments`, an empty mapping from entry id to concept ids, as you work.

When these steps say "the zero result", it is the outputs `concepts_assigned` 0, `new_concept_candidates` empty, and `concept_errors` as they stand.

## Phase 1: Read the index and the graph
Outputs: the target entries, and the concepts there are to assign.

1. IF input `enriched_ids` is not given: EXIT `done` with the zero result. IF input `enriched_ids` is empty: EXIT `done` with the zero result.
2. CALL `files__read_text_file` with the path `{{settings.CORPUS_PATH}}/index.yaml`. IF the result of `files__read_text_file` is an error: add `index.yaml not read: <error>` to `concept_errors` and EXIT `failed` with outputs `reason` set to the error and `concept_errors`, so that `publish` reports it.
3. The target entries are the entries of `index.yaml` whose `id` is one of the ids in "Entries", in the order of "Entries". An id that has no entry in the index is left out and `<id>: no entry in the index` is added to `concept_errors`. IF the list of target entries is empty: EXIT `done` with the zero result.
4. CALL `files__read_text_file` with the path `{{settings.CORPUS_PATH}}/graph.yaml`. There is no concept to assign if any of these holds, and then EXIT `done` with the zero result: IF the result of `files__read_text_file` is an error; IF `concepts` of `graph.yaml` is not given; IF `concepts` of `graph.yaml` is empty. OTHERWISE: read the reference at the end of this node. The id of a concept is its key under `concepts`, and an entry belongs to a concept by having the id in its own `concepts` list.

## Phase 2: Assign concepts
Outputs: `concepts_assigned`, `new_concept_candidates`.

Only the existing concepts of `graph.yaml` are assigned: inventing a concept is a person's decision. Only a target entry whose `concepts` is empty or missing is looked at; a target entry that already has concepts keeps them.

TODO.set: one item for each target entry that has no concepts, in the order of "Entries", the item's id being the entry's id.
FOR EACH entry IN the todo list: steps 5-6.

5. TODO.update the entry to `in_progress`. Match the entry against each concept of the graph, using the entry's `tags`, `keywords`, `title` and `summary`:
   1. Tag overlap: a tag or keyword of the entry is one of the `tags` of the concept.
   2. Description match: words of the concept's `label` or `description` appear in the entry's title or summary.

   The entry gets every concept that has at least one signal of each of the two kinds, or at least two tag overlaps from the first alone. An entry may get several concepts. DECIDE whether any concept qualifies:
   - some concept qualifies → go on to step 6.
   - none qualifies → the entry is unmatched: TODO.update the entry to `skipped` with the note "no concept qualifies", then go on to the next entry.
   If it fits neither, the entry is unmatched.
6. The entry has concepts. Add the entry's id to `assignments`, with the list of the ids of its concepts. TODO.update the entry to `done`.
7. When every such entry has been looked at, group the unmatched entries, those of step 5 that no concept qualified for. Make the groups in this order: first the directory groups, one for each directory of the entries' `path`, taken in the order of the directory paths; then the tag groups, one for each tag the entries have, taken in the order of the tags. A `path` with no directory (a file at the root of its source, directory `.`) forms no directory group. An entry stays in the first group it joins and is left out of the later ones. Each group of three entries or more is then a new concept candidate: `label` a name for the group proposed from its directory or its tag, `evidence` the ids of its entries. Add them to `new_concept_candidates`. Do not write them to `graph.yaml`.
8. IF `assignments` is empty: go to step 10.
9. CALL `set_concepts` with `assignments`, every entry in one call. Set `concepts_assigned` to the `assigned` it returns. IF the result of `set_concepts` is an error: add `index update failed: <error>` to `concept_errors` and go to step 10.
10. EXIT `done` with outputs `concepts_assigned`, `new_concept_candidates` and `concept_errors`.

## Errors

| Error | Behaviour |
|-------|-----------|
| `error:` on `index.yaml` (step 2) | EXIT `failed` with the error in `reason` and in `concept_errors`. |
| `error:` on `graph.yaml` (step 4) | There is no concept to assign: EXIT `done` with the zero result. |
| `set_concepts` returns an error (step 9) | Add `index update failed: <error>` to `concept_errors`; nothing is assigned. |

## Reference

{{include includes/graph/schema.md}}
