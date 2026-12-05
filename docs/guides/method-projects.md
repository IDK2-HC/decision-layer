# Project and SDK compatibility

Use the [Method and Recipe authoring guide](authoring.md) for current Method and Recipe authoring.

## Work on a file-authored project

```bash
decision-layer init my_team
cd my_team
python -m pip install -e '.[test]'
decision-layer check
decision-layer test
decision-layer serve --reload
```

The starter project and earlier file-authored projects can continue to export their registered functions using the [Method API](../reference/method-contract.md). Operator-installed plain bundles include generated release metadata alongside their author files. The checked release, rather than the app process, owns Python registration for those bundles.

Agent MCP saves validated Methods in the server's asset store. Web and MCP save validated Recipe versions. Use Git for reviewed project files. Older method and recipe versions remain readable through their recorded Run evidence.

## Write a Skill

See [the authoring guide](authoring.md#author-the-method).

## Write a Recipe

See [the authoring guide](authoring.md#compose-and-validate-the-recipe).
