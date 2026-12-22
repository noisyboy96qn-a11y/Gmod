#!/usr/bin/env python3
"""Fetch Brave's currently enabled default lists plus the Vietnamese list."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

CATALOG_URL = "https://raw.githubusercontent.com/brave/adblock-resources/master/filter_lists/list_catalog.json"
USER_AGENT = "YTCar-BraveAdblock/1.0 (Android WebView adblock integration)"
MAX_LIST_BYTES = 30 * 1024 * 1024
REQUIRED_COMPONENTS = (
    ("default", "Brave Default Adblock Filters"),
    ("4D715457-307C-4383-8873-73A2FD263F71", "Brave Default Privacy Filters"),
    ("E99CBD02-FFD1-4651-9BDD-6A9ED7B87819", "Brave First Party Adblock Filters"),
)


def fetch(url: str, attempts: int = 3) -> bytes:
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            request = Request(url, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
            with urlopen(request, timeout=90) as response:
                data = response.read(MAX_LIST_BYTES + 1)
                if len(data) > MAX_LIST_BYTES:
                    raise RuntimeError(f"Filter list exceeds {MAX_LIST_BYTES} bytes: {url}")
                if response.status < 200 or response.status >= 300:
                    raise RuntimeError(f"HTTP {response.status} while downloading {url}")
                return data
        except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as error:
            last_error = error
            if attempt + 1 < attempts:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"Unable to download {url}: {last_error}")


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: download-brave-filterlists.py OUTPUT_FILTERS OUTPUT_SOURCES")

    output_filters = Path(sys.argv[1])
    output_sources = Path(sys.argv[2])
    catalog = json.loads(fetch(CATALOG_URL).decode("utf-8"))

    by_uuid = {str(item.get("uuid", "")).upper(): item for item in catalog}
    entries = []
    for component_uuid, expected_title in REQUIRED_COMPONENTS:
        entry = by_uuid.get(component_uuid.upper())
        if entry is None:
            raise SystemExit(f"Required Brave component missing from catalog: {expected_title}")
        if entry.get("default_enabled") is not True:
            raise SystemExit(f"Brave component is no longer default-enabled: {expected_title}")
        entries.append(entry)

    # Include all current Vietnamese regional components, not just the first match.
    vietnamese_entries = [
        item for item in catalog
        if any(str(lang).lower().split("-")[0] == "vi" for lang in item.get("langs", []))
        and item not in entries
    ]
    if not vietnamese_entries:
        raise SystemExit("Vietnamese regional adblock list not found in Brave catalog")
    entries.extend(vietnamese_entries)

    sources: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    for entry in entries:
        for source in entry.get("sources", []):
            url = str(source.get("url", "")).strip()
            title = str(source.get("title") or entry.get("title") or url).strip()
            if url and url not in seen_urls:
                seen_urls.add(url)
                sources.append((title, url))

    if len(sources) < 20:
        raise SystemExit(f"Unexpectedly small Brave filter bundle: {len(sources)} sources; a required component may be incomplete")

    output_filters.parent.mkdir(parents=True, exist_ok=True)
    all_rules: list[str] = []
    source_report = [
        "YTCar Brave Adblock filter sources",
        "Primary catalog: " + CATALOG_URL,
        "Components selected from Brave's live catalog:",
        *[
            f"    - {entry.get('title', entry.get('uuid'))} (uuid={entry.get('uuid')}, default_enabled={entry.get('default_enabled', False)})"
            for entry in entries
        ],
        "Regional language: Vietnamese (all catalog entries tagged vi)",
        "",
    ]

    total_bytes = 0
    total_lines = 0
    for index, (title, url) in enumerate(sources, start=1):
        raw = fetch(url)
        text = raw.decode("utf-8-sig", errors="strict")
        if "\x00" in text:
            raise SystemExit(f"Unexpected binary content in filter source: {url}")
        if not text.endswith("\n"):
            text += "\n"
        lines = text.splitlines()
        rule_lines = sum(
            1 for line in lines
            if line.strip() and not line.lstrip().startswith(("!", "[", "#"))
        )
        if not lines:
            raise SystemExit(f"Empty filter source: {url}")
        all_rules.append(f"! ===== {title} =====\n{text}")
        total_bytes += len(raw)
        total_lines += len(lines)
        source_report.append(
            f"{index:02d}. {title}\n"
            f"    URL: {url}\n"
            f"    Downloaded: {len(raw)} bytes; lines: {len(lines)}; candidate rules: {rule_lines}"
        )
        print(f"Downloaded {index}/{len(sources)}: {title} ({len(raw)} bytes)")

    merged = "\n".join(all_rules)
    if total_lines < 10000 or len(merged) < 500_000:
        raise SystemExit(
            f"Filter bundle looks incomplete: {total_lines} lines, {len(merged)} chars"
        )

    digest = hashlib.sha256(merged.encode("utf-8")).hexdigest()
    output_filters.write_text(merged, encoding="utf-8")
    output_sources.write_text(
        "\n".join(source_report)
        + f"\n\nTotal sources: {len(sources)}"
        + f"\nTotal downloaded bytes: {total_bytes}"
        + f"\nTotal lines: {total_lines}"
        + f"\nMerged SHA-256: {digest}\n",
        encoding="utf-8",
    )
    output_filters.with_suffix(".sha256").write_text(digest + "\n", encoding="utf-8")

    print(f"FILTER_SOURCES={len(sources)}")
    print(f"FILTER_LINES={total_lines}")
    print(f"FILTER_SHA256={digest}")
    print(f"FILTER_FILE={output_filters}")


if __name__ == "__main__":
    main()
