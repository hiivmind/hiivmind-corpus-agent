---
name: graph/show
description: Show the concept graph of the corpus named in the settings - each concept with how many entries name it and its tags, each relationship, and when the graph was made - as a person reads it. Changes nothing.
outputs:
  concepts: {type: integer}
  relationships: {type: integer}
  report: {type: string, description: the graph as a person reads it}
exits: [shown, failed]
allowed-tools: [graph_overview]
context: none
shows: [report]
---
# Graph show

Shows `graph.yaml` to the person who asked for it. `graph_overview` counts the concepts and relationships and writes the report, and records all three in this node's outputs itself.

Corpus: {{settings.CORPUS_PATH}}.

## Steps

1. CALL `graph_overview`. IF the result of `graph_overview` is an error: EXIT `failed` with output `reason` set to the error.
2. EXIT `shown`. Give no outputs: the call recorded them.
