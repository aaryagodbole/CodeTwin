# Using CodeTwin from an AI coding agent (MCP)

Install with the MCP extra and register the stdio server in your agent's MCP configuration.

```bash
pip install -e ".[mcp]"
```

Example configuration (Claude Code `.mcp.json`, Cursor `.cursor/mcp.json`, VS Code `.vscode/mcp.json`; the
outer key differs per client, the server entry is the same):

```json
{
  "mcpServers": {
    "codetwin": {
      "command": "codetwin-mcp",
      "env": { "CODETWIN_ROOT": "/path/to/project" }
    }
  }
}
```

The project must have a `.codetwin.toml` and a recorded run (`codetwin init && codetwin record`).

| Tool | Returns |
|---|---|
| `verify_change(alpha?, check_new_tests?)` | `proceed` or `run_more`, estimated residual risk, tests to run, reasons and unknowns; with `check_new_tests: true` also `new_tests` (`fail_on_base`, `pass_on_base`, `not_loaded`): the change's new or edited test files run on the base commit. A test that passes there checks behaviour that already existed, not the change (this runs tests, so it is off by default) |
| `get_impact(files)` | tests reaching the files, with evidence types, and unresolved links |
| `why_failed(test)` | outcome timeline, suspect commits and likely cause of a failing test |
| `get_contract_changes(base)` | breaking OpenAPI / JSON-schema changes with consumer code sites, tests and unknowns |
| `get_cross_repo_impact(base)` | consumer files and tests in connected repositories (`[[repos]]`) for the working-tree change, with unknowns |
| `get_symbol_impact(target)` | one function, method or class (`path:Name`, `path:Class.method`, `path:line`): tests that execute it (`runtime`), test files that name it (`static-name`), tests reaching its callers (`via-caller:*`), callers with file and line, and unknowns |
| `recommend_tests(budget?)` | highest-risk tests within a share of full-suite time, and the risk left |
| `explain_decision()` | numbers and reasons behind the last decision |
| `list_decisions(limit?)` | recent stored decisions (newest first, `limit` clamped `1..100`, `selected_count` + up to 20 paths) and summary counts |
| `get_flaky_tests(test?)` | `{flaky, summary}` for tests that both passed and failed on the same commit (each row has `test`, `passes`, `failures`, `commits`, `last_sha`; a failure of a flaky test is not evidence of a regression). `test` is optional and accepts a test file path or a `file::case` node id |

Suggested agent rule: *before opening a pull request, call `verify_change`; if the decision is `run_more`,
run the returned tests and report the result instead of overriding the decision.*
