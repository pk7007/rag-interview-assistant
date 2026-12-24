"""Render the December review from the issue register. Run from the project root."""

import base64
import re
from collections import Counter
from html import escape
from pathlib import Path


def main() -> None:
    source = Path("docs/AUDIT-REGISTER.md").read_text(encoding="utf-8")
    rows = []
    counts: Counter[str] = Counter()
    ids = []
    for line in source.splitlines():
        if not re.match(r"^\| [ABCDP]\d+ \|", line):
            continue
        key, topic, state, evidence, action = [
            escape(field.strip().replace("`", "")) for field in line.split("|")[1:-1]
        ]
        ids.append(key)
        counts[state] += 1
        rows.append(
            f'<article data-state="{state}" id="{key}">'
            f"<div><small>{key} &nbsp; {state}</small><h3>{topic}</h3></div>"
            f"<p>{evidence}</p><p><b>Next step</b> {action}</p></article>"
        )
    if ids[:54] != [f"{group}{i}" for group in "AB" for i in range(1, 28)]:
        raise ValueError("Expected A1 through A27 and B1 through B27 in order")
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate audit IDs")
    filters = "".join(
        f'<button aria-pressed="false" data-filter="{s}">{s} · {counts[s]}</button>'
        for s in ("Open", "Partial", "Fixed", "Measured", "Documented")
    )
    template = Path("scripts/audit.html").read_text(encoding="utf-8")
    template = template.replace("{{count}}", str(len(rows)))
    page = template.replace("<!--filters-->", filters).replace("<!--rows-->", "\n".join(rows))
    screenshot = Path("artifacts/browser-qa/compare.png")
    if screenshot.exists():
        png = base64.b64encode(screenshot.read_bytes()).decode("ascii")
        page = page.replace("comparison-screen.png", "data:image/png;base64," + png)
    else:
        page = re.sub(r"<details>.*comparison-screen\.png.*</details>", "", page)
    target = Path("artifacts/Beacon-audit.html")
    target.parent.mkdir(exist_ok=True)
    target.write_text(page, encoding="utf-8")
    print(target, counts)


if __name__ == "__main__":
    main()
