#!/usr/bin/env python3
"""Build the body of the tracking issue for fixable CVEs in published images.

Reads every Docker Scout SARIF report under a directory (one per image, as
scan-images.yml produces them) and writes three files:

* ``body.md``    - the issue body: one row per advisory and package, with the
                   images it affects, worst severity first.
* ``comment.md`` - a comment listing the findings that are new since the
                   previous body, or empty when nothing is new. A body edit
                   notifies nobody; a comment does.
* ``state.txt``  - ``open`` when there is something to fix, ``clean`` when the
                   scan found nothing, ``error`` when no report could be read
                   (the issue must then be left alone).

The previous body is passed in so the new findings can be told apart: every body
carries the finding keys in a hidden marker line.

Usage: scout_issue.py --reports DIR --tag latest --out DIR [--previous FILE] [--run-url URL]
"""

import argparse
import hashlib
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import summarise_scout as ss  # noqa: E402

MARKER = "<!-- docker-scout-fixable-cves -->"
KEYS_RE = re.compile(r"<!-- scout-keys: (.*?) -->")
# GitHub rejects an issue body over 65536 characters. Keep well clear of it.
MAX_BODY = 60000
WITHDRAWN = "this report has been withdrawn"


def short_key(key):
    """A finding's identity in the hidden marker: 10 hex chars keeps 3000 findings under 33 KB."""
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def _purl_name(purl):
    """pkg:deb/ubuntu/openssl@3.0.2?arch=amd64 -> ('deb', 'openssl', '3.0.2')."""
    match = re.match(r"pkg:([^/]+)/(.+?)@([^?#]+)", purl or "")
    if not match:
        return "", purl or "-", ""
    kind, path, version = match.groups()
    return kind, path.split("/")[-1] if kind in ("deb", "apk", "rpm") else path, version


def findings_of(payload):
    """One dict per (advisory, package) in a Scout SARIF report, withdrawn ones dropped."""
    found = {}
    for run in payload.get("runs") or []:
        rules = {r.get("id"): r for r in (run.get("tool", {}).get("driver", {}).get("rules") or [])}
        for result in run.get("results") or []:
            rule = rules.get(result.get("ruleId"), {})
            if WITHDRAWN in ss._text(rule, "help").lower():
                continue
            props = rule.get("properties", {})
            advisory = result.get("ruleId") or rule.get("id") or "unknown"
            for purl in props.get("purls") or [""]:
                kind, name, version = _purl_name(purl)
                key = f"{advisory}|{purl or name}"
                found[key] = {
                    "key": key,
                    "id": advisory,
                    "severity": ss.severity_of(rule, result),
                    "kind": kind,
                    "package": name,
                    "version": version,
                    "fixed_in": props.get("fixed_version") or "",
                    "url": rule.get("helpUri") or "",
                }
    return list(found.values())


def collect(directory):
    """(findings keyed by advisory|purl with their images, scanned images, unreadable reports)."""
    merged, scanned, unreadable = {}, [], []
    for report in sorted(pathlib.Path(directory).glob("**/*.sarif")):
        image = report.stem.replace("scout-", "", 1)
        try:
            payload = json.loads(report.read_text())
        except (OSError, json.JSONDecodeError):
            unreadable.append(image)
            continue
        scanned.append(image)
        for finding in findings_of(payload):
            entry = merged.setdefault(finding["key"], {**finding, "images": set()})
            entry["images"].add(image)
    return merged, scanned, unreadable


def previous_keys(text):
    match = KEYS_RE.search(text or "")
    return set(filter(None, match.group(1).split(" "))) if match else set()


def _rank(finding):
    return (ss.SEVERITY_ORDER.index(finding["severity"]), -len(finding["images"]), finding["package"], finding["id"])


def _images_cell(images, scanned):
    if len(images) == len(scanned) and len(scanned) > 1:
        return f"all {len(scanned)}"
    missing = sorted(set(scanned) - set(images))
    if len(images) > 6 and len(missing) <= 3:
        return f"all {len(scanned)} except " + ", ".join(f"`{n}`" for n in missing)
    names = sorted(images)
    shown = ", ".join(f"`{n}`" for n in names[:6])
    return shown + (f" +{len(names) - 6} more" if len(names) > 6 else "")


def _row(finding, scanned, new):
    advisory = f"[{finding['id']}]({finding['url']})" if finding["url"] else finding["id"]
    package = f"`{finding['package']}`" + (f" {finding['version']}" if finding["version"] else "")
    if finding["kind"]:
        package += f" ({finding['kind']})"
    flag = " 🆕" if new else ""
    return (
        f"| {advisory}{flag} | {finding['severity']} | {package} | {finding['fixed_in'] or '-'} "
        f"| {_images_cell(finding['images'], scanned)} |"
    )


def build(findings, scanned, unreadable, tag, namespace, run_url, old_keys):
    """(body, comment, state)."""
    if not scanned:
        return "", "", "error"

    ordered = sorted(findings.values(), key=_rank)
    current = {short_key(f["key"]) for f in ordered}
    new = [f for f in ordered if short_key(f["key"]) not in old_keys] if old_keys else []
    gone = sorted(old_keys - current) if old_keys else []
    tally = ss.counts(ordered)
    summary = ", ".join(f"{tally[s]} {s}" for s in ss.SEVERITY_ORDER if tally.get(s))

    head = [
        MARKER,
        f"Docker Scout found **{len(ordered)} fixable vulnerabilities** ({summary or 'none'}) in the "
        f"`{namespace}/*:{tag}` images on Docker Hub. Every entry has a fixed version available, so "
        "each one is actionable by upgrading the package or the base image.",
        "",
        f"Scanned {len(scanned)} images"
        + (f"; no readable report for: {', '.join(f'`{i}`' for i in unreadable)}" if unreadable else "")
        + (f". Last run: {run_url}" if run_url else "")
        + ".",
        "",
        "Most findings come from a shared layer, so fix them in `base` or `node-base` first. "
        "This issue is updated by the *Docker Scout CVE report* workflow and closed automatically "
        "once a scan finds nothing fixable. 🆕 marks findings that are new since the previous update.",
        "",
        "| Advisory | Severity | Package | Fixed in | Images |",
        "| --- | --- | --- | --- | --- |",
    ]
    new_keys = {f["key"] for f in new}
    # Every finding stays in the marker, shown or not, so a row cut for size is not
    # reported as new again on the next run.
    keys_line = f"<!-- scout-keys: {' '.join(sorted(current))} -->"
    budget = MAX_BODY - len(keys_line) - len("\n".join(head)) - 200
    rows = []
    for count, finding in enumerate(ordered):
        row = _row(finding, scanned, finding["key"] in new_keys)
        if len(row) + 1 > budget:
            rows.append(f"\n_{len(ordered) - count} more rows left out to fit the issue size limit._")
            break
        rows.append(row)
        budget -= len(row) + 1
    body = "\n".join(head + rows) + "\n\n" + keys_line + "\n"

    comment = ""
    if new or gone:
        lines = []
        if new:
            lines.append(
                f"**{len(new)} new fixable {'vulnerability' if len(new) == 1 else 'vulnerabilities'}** "
                f"in `:{tag}` since the previous scan:"
            )
            lines.append("")
            lines += [
                f"- {f['id']} ({f['severity']}) in `{f['package']}` {f['version']}, fixed in "
                f"{f['fixed_in'] or '-'}: {_images_cell(f['images'], scanned)}"
                for f in new[:50]
            ]
            if len(new) > 50:
                lines.append(f"- … and {len(new) - 50} more, see the table above.")
        if gone:
            if lines:
                lines.append("")
            lines.append(
                f"{len(gone)} previously reported {'finding is' if len(gone) == 1 else 'findings are'} "
                "no longer present."
            )
        if run_url:
            lines += ["", f"Run: {run_url}"]
        comment = "\n".join(lines) + "\n"

    return body, comment, "open" if ordered else "clean"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--reports", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tag", default="latest")
    parser.add_argument("--namespace", default="selenium")
    parser.add_argument("--previous", help="File holding the current issue body, if there is one.")
    parser.add_argument("--run-url", default="")
    args = parser.parse_args(argv)

    old = pathlib.Path(args.previous).read_text() if args.previous and pathlib.Path(args.previous).is_file() else ""
    findings, scanned, unreadable = collect(args.reports)
    body, comment, state = build(
        findings, scanned, unreadable, args.tag, args.namespace, args.run_url, previous_keys(old)
    )
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "body.md").write_text(body)
    (out / "comment.md").write_text(comment)
    (out / "state.txt").write_text(state + "\n")
    print(f"state={state} findings={len(findings)} scanned={len(scanned)} unreadable={len(unreadable)}")
    return 1 if state == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
