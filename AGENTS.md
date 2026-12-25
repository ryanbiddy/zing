# Agents

Zing is a local video tool: Python package `myzing`, CLI `zing`, MCP server
`zing serve-mcp`. Guides are in [docs/](docs/), starting with
[docs/DEVELOPER-GUIDE.md](docs/DEVELOPER-GUIDE.md).

## Set up and test

Commands are bash. On Windows use Git Bash.

```bash
uv sync --frozen --all-extras
uv run --frozen zing doctor
UOINK_URL=http://127.0.0.1:1 uv run --frozen pytest -ra      # full suite
uv run --frozen python -m tools.eval.public_tree             # no paths, tokens or stray media
```

## Before you say done or approve

- Authors follow [verify.md](verify.md). Tests passing is not the bar. It has
  the real cases CI cannot see and the ones known to fail today.
- Reviewers follow [REVIEW.md](REVIEW.md): what failure looks like, what each
  risk tier needs, and the three-round cap.

## Limits

- This repo is public. No machine paths, tokens or private data in any file.
- Test in a throwaway folder (`--workspace DIR` or `ZING_HOME`), never a real library.
- Work goes through a pull request to `main`. Agents never tag, publish or release.
