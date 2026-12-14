---
name: graph/add-concept
description: Add a concept to the graph of the corpus named in the settings, with the index entries that belong to it, agreed with the person - its label, its members, its description and tags. Writes graph.yaml and index.yaml through add_concept only, and never adds an error to the graph.
inputs:
  label: the concept's label, as a person would write it
outputs:
  graph_changes:
    type: object
    required: [concepts, relationships]
    properties:
      concepts: {type: array, items: {type: string}}
      relationships: {type: array, items: {type: array, items: {type: string}}}
  graph_issues:
    type: array
    items:
      type: object
      required: [severity, rule, detail]
      properties:
        severity: {enum: [error, warning]}
        rule: {type: string}
        detail: {type: string}
exits: [added, declined, failed]
preconditions:
  - {tool: graph_writable, message: "graph.yaml is schema version 1: migrate it first"}
allowed-tools: [concept_id, search_entries, embeddings_status, files__read_text_file, add_concept]
context: none
---
# Add concept

Adds one concept to `graph.yaml` with the entries of `index.yaml` that belong to it. The person decides the label, which entries belong, and the description and tags; `add_concept` makes the id from the label, writes the concept and each member's `concepts` in one go, keeps the concepts each member has, and writes nothing if the write would add an error to the graph. When it writes, it records `graph_changes` and `graph_issues` in this node's outputs itself. Never write `graph.yaml` or `index.yaml` any other way.

Corpus: {{settings.CORPUS_PATH}}.
Label: {{input.label}}.

## Phase 1: The label
Outputs: the concept's label and id.

1. IF input `label` is not given: ASK "What is the concept called?" and take the answer as the label.
2. CALL `concept_id` with the label. It returns `id` and `exists`.
3. IF the result of step 2: exists is true: ASK "The concept `<id>` exists already. Give another label, or say stop." Then DECIDE what the answer means:
   - stop → EXIT `declined` with output `reason` set to "the concept <id> exists already".
   - another label → take the answer as the label, then REPEAT steps 2-3 UNTIL the result of step 2: exists is false, AT MOST 3 times; then EXIT `declined` with the same `reason` for the last label.
   If it fits neither, take the answer as the label.

## Phase 2: The members
Outputs: the entries that belong to the concept.

4. CALL `embeddings_status`. IF the result of `embeddings_status` is `ready`: CALL `search_entries` with the label as `query`; the candidates are the entries it returns, best first. OTHERWISE: CALL `files__read_text_file` with the path `{{settings.CORPUS_PATH}}/index.yaml`, and choose the candidates yourself: the entries whose `title`, `summary`, `tags` or `keywords` are about the label, best first. Take at most 15.
5. ASK "These entries look like <label>:", then one line for each candidate, `<n>. <id> (<title>)`, then "Which belong?". The answer names them by number, by id, or says none. The members are the candidates it names, in the order of the list; with none, the concept has no members.

## Phase 3: Description and tags, then the write
Outputs: `graph_changes`, `graph_issues`.

6. Write a one-line description of the concept from the members' titles and summaries (or from the label when there are none), and propose at most four tags from the members' tags. ASK "I'd describe <label> as \"<description>\", with tags [<tags>]. Keep, or change?". Then DECIDE what the answer means:
   - change → use what it says.
   - keep → go on with the description and tags as proposed.
   If it fits neither, keep them as proposed.
7. CALL `add_concept` with `label`, `description`, `tags` and `entry_ids` the ids of the members. IF the result of `add_concept`: ok is false: EXIT `failed` with output `reason` set to its `reason`, and its `errors` after it when there are any.
8. EXIT `added`. Give no outputs: the call recorded them.

## Errors

| Error | Behaviour |
|-------|-----------|
| `graph.yaml` is schema version 1 | The node does not start: "graph.yaml is schema version 1: migrate it first". |
| The concept exists (step 3) | Ask for another label; `declined` when the person stops. |
| `add_concept` returns `ok` false (step 7) | EXIT `failed` with its reason: nothing was written. |

## Reference

{{include includes/graph/schema.md}}
