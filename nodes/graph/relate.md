---
name: graph/relate
description: Add relationships between the concepts of the corpus named in the settings - the one given, or the candidates the person confirms in one question. Writes graph.yaml through add_relationships only, and never adds an error to the graph.
inputs:
  from: the concept the relationship goes from, by id
  to: the concept it goes to, by id
  type: the relationship's type
  evidence: an entry id that shows the link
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
exits: [related, nothing-to-relate, declined, failed]
preconditions:
  - {tool: graph_exists, message: "The corpus has no graph.yaml."}
  - {tool: graph_writable, message: "graph.yaml is schema version 1: migrate it first"}
allowed-tools: [graph_overview, relationship_candidates, add_relationships]
context: none
---
# Relate

Adds typed relationships between existing concepts of `graph.yaml`, each with origin `manual`. `add_relationships` checks every one before it writes - both ends must be concepts, the type must be in the vocabulary - skips one the graph has already, writes the rest in one go, and writes nothing if the write would add an error to the graph. When it writes, it records `graph_changes` and `graph_issues` in this node's outputs itself. Never write `graph.yaml` any other way.

Corpus: {{settings.CORPUS_PATH}}.
From: {{input.from}}. To: {{input.to}}. Type: {{input.type}}. Evidence: {{input.evidence}}.

## Phase 1: Which relationships
Outputs: the relationships to add.

1. IF "From" is given, "To" is given and "Type" is given: the relationship to add is that one, with input `evidence` as its `evidence` when it is given. Go to step 5.
2. CALL `relationship_candidates`. IF the result of `relationship_candidates` is empty: EXIT `nothing-to-relate` with output `reason` set to "No two concepts look related that are not already".
3. FOR EACH candidate IN the result of step 2: choose the type that fits best from the vocabulary of the reference at the end of this node, reading the reasons and, when you need them, the concepts' labels and descriptions from `graph_overview`. A candidate's `from` and `to` may be swapped when the type reads the other way round (`includes`, `depends-on` and `extends` have a direction).
4. ASK, once for all the candidates: "These concepts look related - answer each with confirm, a type, or skip:", then one line for each, `<n>. <from> → <to>   Reason: <reasons>   Suggested: <type>`. From the answer, the relationships to add are the candidates confirmed, each with the type the answer gives or the suggested one. A candidate the answer does not name is skipped. IF the relationships to add is empty: EXIT `declined` with output `reason` set to "The person confirmed none".

## Phase 2: Write
Outputs: `graph_changes`, `graph_issues`.

5. CALL `add_relationships` with the relationships to add, each `{from, type, to}` and `evidence` when there is one.
6. IF the result of step 5: ok is false: DECIDE what its `reason` says:
   - an end is not a concept, or a type is not a relationship type → EXIT `declined` with output `reason` set to that reason.
   - another reason → EXIT `failed` with output `reason` set to its `reason`, and its `errors` after it when there are any.
   If it fits neither, EXIT `failed` as for another reason.
7. IF the result of step 5: relationships is not given (the call leaves out an empty field: each was in `existing`): EXIT `nothing-to-relate` with output `reason` set to "The graph has these relationships already".
8. EXIT `related`. Give no outputs: the call recorded them.

## Errors

| Error | Behaviour |
|-------|-----------|
| No `graph.yaml`, or one of schema version 1 | The node does not start, with the precondition's message. |
| An end that is not a concept, or a type outside the vocabulary (step 6) | EXIT `declined` with the reason; nothing was written. |
| `add_relationships` refuses for another reason (step 6) | EXIT `failed` with it; nothing was written. |

## Reference

{{include includes/graph/schema.md}}
