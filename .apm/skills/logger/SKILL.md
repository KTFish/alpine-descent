---
name: logger
description: >-
  Minimalist structlog convention for CLI scripts in this repository:
  colorful terminal output on stderr while keeping stdout clean.
---

# Logger Conventions

Use `structlog` for CLI scripts so terminal runs are colorful and readable, while `stdout` stays clean for command output.

## Preferences

- **Renderer**: Use `structlog.dev.ConsoleRenderer(colors=True)` (never `JSONRenderer` for interactive CLI output).
- **Stream**: Log to `sys.stderr` via `structlog.PrintLoggerFactory(file=sys.stderr)`.
- **Processors**: `add_log_level`, `TimeStamper(fmt="iso")`, `ConsoleRenderer(colors=True)`.
- **Performance**: Set `cache_logger_on_first_use=True`.

## Minimal Setup

```python
import sys
import structlog

structlog.configure(
    processors=[
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.dev.ConsoleRenderer(colors=True),
    ],
    logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
    cache_logger_on_first_use=True,
)
log = structlog.get_logger(__name__)
```
