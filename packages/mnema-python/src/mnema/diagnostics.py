"""Structured logging + friendly error reporting for Mnema.

When something goes wrong, users get a clear message telling them:

1. What happened (the error)
2. What to try (a hint, when we can guess)
3. How to report it (a pre-filled issue link with diagnostics attached)

Set ``MNEMA_LOG_LEVEL=DEBUG`` to see verbose logs (backend queries, embed
latency, search scores, …). Set ``MNEMA_LOG_FORMAT=json`` for structured
JSON log lines (requires the ``observability`` extra).

This module also hosts the Prometheus metric registry (counters, histograms,
gauges) that :mod:`mnema.service` instruments. Metrics degrade to no-ops when
``prometheus_client`` isn't installed, so the core package never hard-depends
on the ``observability`` extra.
"""

from __future__ import annotations

import logging
import platform
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mnema.config import MnemaConfig

GITHUB_ISSUES_URL = "https://github.com/mienetic/mnema/issues/new"
GITHUB_BUG_TEMPLATE = (
    GITHUB_ISSUES_URL
    + "?template=bug_report.md&title=Bug%3A%20"
)

# A logger that every module can import. Named "mnema" so users can
# configure it with ``logging.getLogger("mnema")``.
logger = logging.getLogger("mnema")


class _NoOpMetric:
    """Stand-in for a prometheus_client metric when the extra is missing."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def labels(self, **labels: object) -> _NoOpMetric:
        return self

    def inc(self, amount: float = 1) -> None:
        pass

    def dec(self, amount: float = 1) -> None:
        pass

    def observe(self, amount: float) -> None:
        pass

    def set(self, value: float) -> None:
        pass


try:
    from prometheus_client import (
        CollectorRegistry,
        Counter,
        Gauge,
        Histogram,
    )
except ImportError:  # pragma: no cover - exercised only without [observability]
    CollectorRegistry = None  # type: ignore[assignment,misc]
    Counter = Gauge = Histogram = _NoOpMetric  # type: ignore[assignment,misc]

# A private registry so re-importing this module (e.g. in tests that reload
# mnema) never trips the "Duplicated timeseries" error on the default registry.
registry = CollectorRegistry() if CollectorRegistry is not None else None

# --- Prometheus metrics ----------------------------------------------------
memories_total = Counter(
    "mnema_memories_total",
    "Memories added/searched/forgotten/updated",
    ["operation"],
    registry=registry,
)
embed_latency = Histogram(
    "mnema_embed_latency_seconds",
    "Embedding call latency in seconds",
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
    registry=registry,
)
backend_latency = Histogram(
    "mnema_backend_latency_seconds",
    "Backend operation latency in seconds",
    ["operation"],
    buckets=[0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5],
    registry=registry,
)
memory_count = Gauge("mnema_memory_count", "Total number of stored memories", registry=registry)


def metrics_payload() -> tuple[bytes, str] | None:
    """Prometheus exposition ``(payload, content_type)`` for a /metrics route.

    Returns ``None`` when ``prometheus_client`` isn't installed (the
    ``[observability]`` extra is missing) so the caller can respond with a
    helpful error. Framework-free — usable from both the FastAPI REST app and
    the FastMCP HTTP transport.
    """
    try:
        from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
    except ImportError:
        return None
    if registry is None:
        return None
    return generate_latest(registry), CONTENT_TYPE_LATEST


def configure_logging(level: str = "WARNING", log_format: str = "text") -> None:
    """Set up the ``mnema`` logger.

    Args:
        level: One of ``DEBUG``, ``INFO``, ``WARNING``, ``ERROR``.
            Defaults to ``WARNING`` (quiet). Set ``MNEMA_LOG_LEVEL=DEBUG``
            for verbose output.
        log_format: ``text`` (default) or ``json`` for structured logs
            (requires the ``observability`` extra; falls back to text when
            ``pythonjsonlogger`` is unavailable).
    """
    numeric_level = getattr(logging, level.upper(), logging.WARNING)
    handler = logging.StreamHandler(sys.stderr)
    if log_format == "json":
        try:
            from pythonjsonlogger.json import JsonFormatter

            handler.setFormatter(JsonFormatter())
        except ImportError:
            logger.warning(
                "MNEMA_LOG_FORMAT=json requires the 'observability' extra "
                "(pip install 'mnema-mcp[observability]') — falling back to text."
            )
            handler.setFormatter(_text_formatter())
    else:
        handler.setFormatter(_text_formatter())
    # Replace any existing handlers so re-configuring (e.g. in tests) is safe.
    logger.handlers = [handler]
    logger.setLevel(numeric_level)
    logger.propagate = False  # avoid duplicate output via root logger


def _text_formatter() -> logging.Formatter:
    return logging.Formatter(
        fmt="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _gather_diagnostics(config: MnemaConfig | None = None) -> dict[str, str]:
    """Collect environment info for bug reports."""
    from mnema._version import __version__

    info: dict[str, str] = {
        "mnema_version": __version__,
        "python": sys.version.split()[0],
        "platform": f"{platform.system()} {platform.machine()}",
    }
    if config is not None:
        info["backend"] = config.backend
        info["embedding"] = config.embedding
        info["embedding_model"] = config.embedding_model
        info["transport"] = config.transport
    return info


def format_diagnostics(config: MnemaConfig | None = None) -> str:
    """Return a human-readable diagnostics block for pasting into an issue."""
    diag = _gather_diagnostics(config)
    lines = ["<details><summary>Environment</summary>", ""]
    for key, val in sorted(diag.items()):
        lines.append(f"- **{key}**: {val}")
    lines += ["", "</details>", ""]
    return "\n".join(lines)


def format_error_report(
    error: BaseException,
    *,
    config: MnemaConfig | None = None,
    context: str = "",
) -> str:
    """Build a user-friendly error message with a pre-filled issue link.

    Args:
        error: The exception that occurred.
        config: Optional config (adds backend/embedding info to the report).
        context: Optional one-line context (e.g. "during mnema search").

    Returns:
        A multi-line string to print to stderr.
    """
    import traceback
    from urllib.parse import quote

    error_type = type(error).__name__
    error_msg = str(error)[:200]
    diag = _gather_diagnostics(config)

    # Build a compact title for the issue link.
    title_parts = [error_type]
    if context:
        title_parts.append(context)
    title = quote(" ".join(title_parts))

    # Build the body — the user copies this into the issue body field.
    body_lines = [
        "## Error",
        "",
        f"**Type**: `{error_type}`",
        f"**Message**: `{error_msg}`",
    ]
    if context:
        body_lines.append(f"**Context**: {context}")
    body_lines += ["", "## Environment", ""]
    for key, val in sorted(diag.items()):
        body_lines.append(f"- **{key}**: `{val}`")
    body_lines += ["", "## Traceback", "", "```"]
    body_lines.extend(traceback.format_exception(type(error), error, error.__traceback__))
    body_lines += ["```"]
    body = quote("\n".join(body_lines))

    issue_url = f"{GITHUB_ISSUES_URL}?title={title}&body={body}"

    # The message shown to the user on stderr.
    msg = [
        f"\n{'='*60}",
        f"  ✗ {error_type}: {error_msg}",
    ]
    if context:
        msg.append(f"    ({context})")
    msg += [
        f"{'='*60}",
        "",
        "  This looks like a bug. You can help fix it by opening an issue:",
        "",
        f"  {issue_url}",
        "",
        "  The link pre-fills the error details + environment info for you.",
        "  Just click it, review, and submit.",
        "",
        "  Or run again with MNEMA_LOG_LEVEL=DEBUG for verbose logs:",
        "    MNEMA_LOG_LEVEL=DEBUG mnema <command>",
        f"{'='*60}\n",
    ]
    return "\n".join(msg)


def install_excepthook(config: MnemaConfig | None = None) -> None:
    """Install a global exception hook that prints a friendly error report.

    When an unhandled exception crashes the CLI/server, instead of a raw
    traceback, the user sees a clear message with a pre-filled issue link.

    Args:
        config: Optional config — included in the diagnostic info.
    """
    original = sys.excepthook

    def _hook(exc_type, exc_value, exc_tb):
        # Don't intercept KeyboardInterrupt — let it exit quietly.
        if issubclass(exc_type, KeyboardInterrupt):
            original(exc_type, exc_value, exc_tb)
            return
        # MnemaError subclasses are "expected" errors (bad config, missing
        # memory, etc.) — print them cleanly without the bug-report noise.
        from mnema.errors import MnemaError

        if isinstance(exc_value, MnemaError):
            print(f"Error: {exc_value}", file=sys.stderr)
            return
        # Everything else is unexpected → show the friendly report.
        print(format_error_report(exc_value, config=config), file=sys.stderr)

    sys.excepthook = _hook


__all__ = [
    "backend_latency",
    "configure_logging",
    "embed_latency",
    "format_diagnostics",
    "format_error_report",
    "install_excepthook",
    "logger",
    "memories_total",
    "memory_count",
    "metrics_payload",
]
