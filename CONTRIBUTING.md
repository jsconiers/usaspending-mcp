# Contributing

Issues and pull requests welcome.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python test_usaspending.py   # offline tests (no network)
```

Keep the server's stdout clean — a stdio MCP server must log only to stderr.

## Scope

This server wraps the public USAspending.gov REST API
(`https://api.usaspending.gov/`). No API key is required; please be considerate
with request volume.
