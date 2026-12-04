from datetime import datetime, timezone
from html import escape

from urban_analytics.quality.runner import CheckResult, Outcome

MAX_FAILURES_IN_MESSAGE = 8
MAX_LISTED_VALUES = 5


def short(value) -> str:
    if value is None:
        return ""
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, dict) and "quantiles" in value:
        return ", ".join(f"p{round(q * 100)}={short(v)}" for q, v in zip(value["quantiles"], value["values"]))
    if isinstance(value, (list, tuple)) and value and all(isinstance(item, (list, tuple)) for item in value):
        return ", ".join(f"({short(item)})" for item in value)
    if isinstance(value, (list, tuple)):
        return ", ".join(short(item) for item in value) if len(value) <= MAX_LISTED_VALUES else f"{len(value)} values"
    return str(value)


def evidence(outcome: Outcome) -> str:
    if outcome.error:
        return f"error: {outcome.error}"
    if outcome.unexpected_count:
        sample = f"; e.g. {short(outcome.sample)}" if outcome.sample else ""
        share = outcome.unexpected_percent
        share_text = "<0.01" if share < 0.01 else f"{share:.2f}"
        rows = "row" if outcome.unexpected_count == 1 else "rows"
        return f"{outcome.unexpected_count:,} {rows} ({share_text} %){sample}"
    if outcome.observed is not None:
        return f"observed {short(outcome.observed)}"
    return ""


def telegram_summary(result: CheckResult) -> str:
    icon = "✅" if result.success else "❌"
    share = 100 * result.passed / len(result.outcomes)
    lines = [
        f"{icon} <b>{escape(result.title)}</b> · {escape(result.month)}",
        f"{result.passed}/{len(result.outcomes)} checks passed ({share:.0f} %) · {result.rows:,} rows · {result.seconds} s",
    ]
    if result.failures:
        lines.append("")
        lines.append("<b>Failed checks</b>")
        for outcome in result.failures[:MAX_FAILURES_IN_MESSAGE]:
            lines.append(f"• {escape(outcome.description)}")
            if evidence(outcome):
                lines.append(f"   <i>{escape(evidence(outcome))}</i>")
        hidden = len(result.failures) - MAX_FAILURES_IN_MESSAGE
        if hidden > 0:
            lines.append(f"… and {hidden} more in the report")
    return "\n".join(lines)


STYLE = """
body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f5f6f8;color:#1d2433}
main{max-width:960px;margin:0 auto;padding:24px 16px}
h1{font-size:22px;margin:0 0 4px}
.meta{color:#5b6475;font-size:13px;margin-bottom:20px}
section{background:#fff;border-radius:10px;padding:16px;margin-bottom:16px;box-shadow:0 1px 2px rgba(0,0,0,.06)}
h2{font-size:17px;margin:0 0 4px}
.badge{display:inline-block;border-radius:12px;padding:2px 10px;font-size:12px;font-weight:600}
.ok{background:#e3f6ea;color:#17703a}.fail{background:#fde8e8;color:#b42318}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:12px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid #eceef2;vertical-align:top}
th{color:#5b6475;font-weight:600}
td.status{white-space:nowrap}
code{font-size:12px;color:#5b6475}
"""


def section(result: CheckResult) -> str:
    rows = "".join(
        "<tr>"
        f"<td class='status'>{'✅' if outcome.success else '❌'}</td>"
        f"<td>{escape(outcome.description)}<br><code>{escape(outcome.expectation)}</code></td>"
        f"<td>{escape(outcome.column or '')}</td>"
        f"<td>{escape(evidence(outcome))}</td>"
        "</tr>"
        for outcome in sorted(result.outcomes, key=lambda item: item.success)
    )
    badge = "<span class='badge ok'>passed</span>" if result.success else "<span class='badge fail'>failed</span>"
    return (
        f"<section><h2>{escape(result.title)} · {escape(result.month)} {badge}</h2>"
        f"<div class='meta'>{result.passed}/{len(result.outcomes)} checks passed · {result.rows:,} rows · "
        f"{result.seconds} s</div>"
        f"<table><tr><th></th><th>Check</th><th>Column</th><th>Result</th></tr>{rows}</table></section>"
    )


def html_report(results: list[CheckResult]) -> str:
    created = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    passed = sum(result.passed for result in results)
    total = sum(len(result.outcomes) for result in results)
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>Data quality report</title><style>{STYLE}</style></head><body><main>"
        f"<h1>Data quality report</h1><div class='meta'>{created} · {passed}/{total} checks passed · "
        "Great Expectations</div>"
        + "".join(section(result) for result in results)
        + "</main></body></html>"
    )
