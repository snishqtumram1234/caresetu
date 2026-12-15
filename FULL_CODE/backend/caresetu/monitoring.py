"""Chunk 19: error reports to Sentry, with no patient text.

Off unless SENTRY_DSN is set. Every event is rebuilt from an allow-list: the
error type and where in our code it happened. Messages (they can quote the
summary), request data (URLs hold share tokens), breadcrumbs, variables and
extras are dropped. No tracing, no breadcrumbs.
"""

import os
from typing import Any, cast

import sentry_sdk
from dotenv import load_dotenv
from sentry_sdk.types import Event, Hint

KEEP = ("event_id", "level", "platform", "timestamp", "environment", "release")
FRAME = ("filename", "module", "function", "lineno", "in_app")


def scrub(event: Event, hint: Hint) -> Event | None:
    out: dict[str, Any] = {k: event[k] for k in KEEP if k in event}  # type: ignore[literal-required]
    values = []
    for exc in (event.get("exception") or {}).get("values") or []:
        frames = (exc.get("stacktrace") or {}).get("frames") or []
        values.append(
            {
                "type": exc.get("type"),
                "value": "(removed)",
                "module": exc.get("module"),
                "stacktrace": {
                    "frames": [{k: f[k] for k in FRAME if k in f} for f in frames]
                },
            }
        )
    if values:
        out["exception"] = {"values": values}
    else:
        out["message"] = "(removed)"  # a plain message can quote the summary
    return cast(Event, out)


def init_sentry(transport: Any = None) -> bool:
    """Start Sentry if SENTRY_DSN is set (in the environment or .env)."""
    load_dotenv()
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        transport=transport,
        before_send=scrub,
        before_breadcrumb=lambda crumb, hint: None,
        max_breadcrumbs=0,
        max_request_body_size="never",
        traces_sample_rate=None,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
    )
    return True
