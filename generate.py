#!/usr/bin/env python3
"""Generate Quantumult X rule sets from appshubcc/bett-rules.

Reads the typed classical lists (geo/geosite/classical) and the raw CIDR lists
(geo/geoip), converts them to Quantumult X filter syntax, merges an optional
hand-maintained supplement, and writes bm7-style .list files.

Only the standard library is used.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config" / "categories.json"
SUPPLEMENT_DIR = ROOT / "supplement"
SUMMARY_PATH = ROOT / "SUMMARY.md"

CST = timezone(timedelta(hours=8))

# Body order, matching the convention used by the rule sets this replaces.
RULE_ORDER = [
    "HOST",
    "HOST-SUFFIX",
    "HOST-WILDCARD",
    "HOST-KEYWORD",
    "USER-AGENT",
    "IP-CIDR",
    "IP6-CIDR",
    "IP-ASN",
]
# Header order (counts are omitted for types with nothing to report).
HEADER_ORDER = [
    "HOST",
    "HOST-KEYWORD",
    "HOST-SUFFIX",
    "HOST-WILDCARD",
    "IP-CIDR",
    "IP6-CIDR",
    "IP-ASN",
    "USER-AGENT",
]
# classical list type -> QX type. None means "no equivalent in QX".
CLASSICAL_TYPES = {
    "DOMAIN": "HOST",
    "DOMAIN-SUFFIX": "HOST-SUFFIX",
    "DOMAIN-WILDCARD": "HOST-WILDCARD",
    "DOMAIN-KEYWORD": "HOST-KEYWORD",
    "DOMAIN-REGEX": None,
}
# Third-party Clash/Surge style list -> QX type. None means "no equivalent in QX"
# and the line is dropped (and counted) rather than aborting the build.
LIST_TYPES = {
    "DOMAIN": "HOST",
    "DOMAIN-SUFFIX": "HOST-SUFFIX",
    "DOMAIN-WILDCARD": "HOST-WILDCARD",
    "DOMAIN-KEYWORD": "HOST-KEYWORD",
    "USER-AGENT": "USER-AGENT",
    "IP-CIDR": "IP-CIDR",
    "IP-CIDR6": "IP6-CIDR",
    "IP6-CIDR": "IP6-CIDR",
    "PROCESS-NAME": None,
    "URL-REGEX": None,
    "DOMAIN-REGEX": None,
}
DOMAIN_TYPES = {"HOST", "HOST-SUFFIX", "HOST-WILDCARD", "HOST-KEYWORD"}
MAX_SHRINK = 0.7  # refuse to publish a category that lost more than 30% of its rules

BM7_RAW = (
    "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script"
    "/master/rule/QuantumultX/{cat}/{cat}.list"
)


class GenerateError(RuntimeError):
    pass


def log(msg: str) -> None:
    print(msg, flush=True)


TOKEN = os.environ.get("GITHUB_TOKEN", "")


def fetch(url: str, attempts: int = 3) -> str:
    last = None
    for i in range(attempts):
        try:
            headers = {"User-Agent": "bettrules2qx/1.0 (+github actions)"}
            if TOKEN and url.startswith("https://api.github.com/"):
                headers["Authorization"] = f"Bearer {TOKEN}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=45) as resp:
                payload = resp.read()
            try:
                return payload.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise GenerateError(f"{url}: payload is not valid UTF-8 ({exc})") from exc
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code in (403, 404):
                break
        except Exception as exc:  # noqa: BLE001 - network flakiness
            last = exc
        if i + 1 < attempts:
            time.sleep(3 * (i + 1))
    raise GenerateError(f"failed to fetch {url}: {last}")


def raw_url(cfg: dict, path: str) -> str:
    up = cfg["upstream"]
    return f"https://raw.githubusercontent.com/{up['repo']}/{up['ref']}/{path}"


def upstream_sha(cfg: dict) -> str:
    up = cfg["upstream"]
    api = f"https://api.github.com/repos/{up['repo']}/commits/{up['ref']}"
    try:
        data = json.loads(fetch(api, attempts=1))
        return data["sha"][:7]
    except Exception:  # noqa: BLE001 - provenance is best effort
        return "unknown"


DOMAIN_RE = re.compile(r"^[a-z0-9_*?.-]+$")


def validate(kind: str, value: str, origin: str) -> None:
    """Reject rules the client would silently drop or misread."""
    if not value or value != value.strip() or "," in value or any(c.isspace() for c in value):
        raise GenerateError(f"{origin}: bad value {value!r} for {kind}")
    if kind == "HOST-KEYWORD":
        return
    if kind in DOMAIN_TYPES:
        # Single-label values are legitimate here: geolocation lists carry TLD-level
        # suffixes such as "uk" or brand TLDs, and QX matches them as plain suffixes.
        if not DOMAIN_RE.match(value):
            raise GenerateError(f"{origin}: {value!r} is not a valid host for {kind}")
    elif kind in ("IP-CIDR", "IP6-CIDR"):
        try:
            net = ipaddress.ip_network(value, strict=False)
        except ValueError as exc:
            raise GenerateError(f"{origin}: bad network {value!r}") from exc
        want = 4 if kind == "IP-CIDR" else 6
        if net.version != want:
            raise GenerateError(f"{origin}: {value!r} is IPv{net.version}, expected {kind}")
    elif kind == "IP-ASN":
        if not value.isdigit():
            raise GenerateError(f"{origin}: bad ASN {value!r}")


def parse_classical(text: str) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """Return (rules, dropped_regex, unknown_lines)."""
    rules: list[tuple[str, str]] = []
    dropped: list[str] = []
    unknown: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";") or line.startswith("//"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            unknown.append(line)
            continue
        kind, value = parts[0], parts[1]
        if kind not in CLASSICAL_TYPES:
            unknown.append(line)
            continue
        mapped = CLASSICAL_TYPES[kind]
        if mapped is None:
            dropped.append(line)
            continue
        validate(mapped, value, "source")
        rules.append((mapped, value))
    return rules, dropped, unknown


def parse_geoip(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Split a mixed v4/v6 CIDR list into IP-CIDR / IP6-CIDR."""
    rules: list[tuple[str, str]] = []
    unknown: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            net = ipaddress.ip_network(line, strict=False)
        except ValueError:
            unknown.append(line)
            continue
        kind = "IP-CIDR" if net.version == 4 else "IP6-CIDR"
        rules.append((kind, str(net)))
    return rules, unknown


def parse_rule_lines(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Parse existing QX/supplement lines: TYPE,value[,policy]."""
    rules: list[tuple[str, str]] = []
    skipped: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2 or parts[0] not in RULE_ORDER:
            skipped.append(line)
            continue
        validate(parts[0], parts[1], "supplement")
        rules.append((parts[0], parts[1]))
    return rules, skipped


def parse_list(text: str) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """Parse a third-party Clash/Surge list. Returns (rules, dropped, unknown).

    Extra columns such as ``no-resolve`` are ignored on purpose: every file this
    repo publishes uses the plain ``TYPE,value,policy`` shape, same as the rule
    sets it replaces.
    """
    rules: list[tuple[str, str]] = []
    dropped: list[str] = []
    unknown: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";", "//")):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2 or not parts[1]:
            unknown.append(line)
            continue
        label = parts[0].upper()
        if label not in LIST_TYPES:
            unknown.append(line)
            continue
        kind = LIST_TYPES[label]
        if kind is None:
            dropped.append(line)
            continue
        value = parts[1].lower() if kind in DOMAIN_TYPES else parts[1]
        validate(kind, value, "list")
        rules.append((kind, value))
    return rules, dropped, unknown


def commit_sha(repo: str, ref: str, path: str) -> str:
    """SHA of the last commit that touched ``path`` (provenance for outside lists)."""
    api = (
        f"https://api.github.com/repos/{repo}/commits"
        f"?sha={ref}&path={urllib.parse.quote(path)}&per_page=1"
    )
    try:
        data = json.loads(fetch(api, attempts=1))
        return data[0]["sha"][:7]
    except Exception:  # noqa: BLE001 - provenance is best effort
        return "unknown"


def norm(kind: str, value: str) -> tuple[str, str]:
    return kind, value.lower() if kind in DOMAIN_TYPES else value


def covered_by(kind: str, value: str, suffix_set: set[str], exact_set: set[str]) -> bool:
    """True when an equivalent rule is already present (same policy everywhere)."""
    v = value.lower()
    if kind == "HOST":
        if v in exact_set or v in suffix_set:
            return True
        labels = v.split(".")
        return any(".".join(labels[i:]) in suffix_set for i in range(1, len(labels)))
    if kind == "HOST-SUFFIX":
        if v in suffix_set:
            return True
        labels = v.split(".")
        return any(".".join(labels[i:]) in suffix_set for i in range(1, len(labels)))
    if kind == "HOST-WILDCARD":
        return v in exact_set
    return False


def sort_key(item: tuple[str, str]) -> tuple[int, str]:
    kind, value = item
    return RULE_ORDER.index(kind), value


def render(cat: str, rules: list[tuple[str, str]], cfg: dict, meta: dict[str, str]) -> str:
    counts = {k: 0 for k in HEADER_ORDER}
    for kind, _ in rules:
        counts[kind] += 1
    lines = [f"# NAME: {cat}", f"# AUTHOR: {cfg['author']}", f"# REPO: {cfg['repo_url']}"]
    lines.append(f"# UPDATED: {meta['updated']}")
    lines.append(f"# SOURCE: {meta['source']}")
    for kind in HEADER_ORDER:
        if counts[kind]:
            lines.append(f"# {kind}: {counts[kind]}")
    lines.append(f"# TOTAL: {len(rules)}")
    lines.extend(f"{kind},{value},{cat}" for kind, value in rules)
    return "\n".join(lines) + "\n"


def split_header(text: str) -> tuple[list[str], list[str]]:
    header, body, in_header = [], [], True
    for line in text.splitlines():
        if in_header and line.startswith("#"):
            header.append(line)
            continue
        if in_header and not line.strip():
            continue
        in_header = False
        body.append(line)
    return header, body


def verify(path: Path, cat: str) -> int:
    """Re-read a written file and check the header against the body."""
    text = path.read_text(encoding="utf-8")
    header, body = split_header(text)
    body = [l for l in body if l.strip()]
    if not body:
        raise GenerateError(f"{cat}: empty rule file")
    total = None
    counts: dict[str, int] = {}
    for line in header:
        if line.startswith("# TOTAL:"):
            total = int(line.split(":", 1)[1])
        elif line.startswith("# ") and ":" in line:
            key, _, val = line[2:].partition(":")
            if key in HEADER_ORDER:
                counts[key] = int(val)
    actual: dict[str, int] = {}
    for line in body:
        kind = line.split(",", 1)[0]
        if kind not in RULE_ORDER:
            raise GenerateError(f"{cat}: unknown rule type {kind!r}")
        actual[kind] = actual.get(kind, 0) + 1
    if total != len(body):
        raise GenerateError(f"{cat}: header TOTAL {total} != {len(body)} rules")
    for kind in HEADER_ORDER:
        if counts.get(kind, 0) != actual.get(kind, 0):
            raise GenerateError(
                f"{cat}: header {kind}={counts.get(kind, 0)} != {actual.get(kind, 0)}"
            )
    seen = set()
    for line in body:
        kind, value = line.split(",")[0], line.split(",")[1]
        key = norm(kind, value)
        if key in seen:
            raise GenerateError(f"{cat}: duplicate rule {line}")
        seen.add(key)
    return len(body)


def build_category(cfg: dict, entry: dict, sha: str, now: str) -> dict:
    name = entry["name"]
    rules: list[tuple[str, str]] = []
    dropped: list[str] = []
    unknown: list[str] = []

    ext = entry.get("list")
    if ext:
        url = f"https://raw.githubusercontent.com/{ext['repo']}/{ext['ref']}/{ext['path']}"
        got, drop, unk = parse_list(fetch(url))
        rules += got
        dropped += drop
        unknown += [f"{ext['path']}: {line}" for line in unk]
        source = f"{ext['repo']}@{commit_sha(ext['repo'], ext['ref'], ext['path'])}"
    else:
        source = f"{cfg['upstream']['repo']}@{sha}"

    for geo in entry.get("geosite", []):
        text = fetch(raw_url(cfg, f"{cfg['upstream']['geosite']}/{geo}.list"))
        got, drop, unk = parse_classical(text)
        rules += got
        dropped += drop
        unknown += [f"{geo}: {line}" for line in unk]

    for geo in entry.get("geoip", []):
        text = fetch(raw_url(cfg, f"{cfg['upstream']['geoip']}/{geo}.list"))
        got, unk = parse_geoip(text)
        rules += got
        unknown += [f"geoip/{geo}: {line}" for line in unk]

    if unknown:
        raise GenerateError(f"{name}: unrecognised source lines: {unknown[:5]}")

    src_keys = {norm(k, v) for k, v in rules}
    before = len(src_keys)
    exact = {v.lower() for k, v in rules if k == "HOST"}
    suffix = {v.lower() for k, v in rules if k == "HOST-SUFFIX"}

    sup_path = SUPPLEMENT_DIR / f"{name}.list"
    sup_keys: set[tuple[str, str]] = set()
    if sup_path.exists():
        sup_rules, skipped = parse_rule_lines(sup_path.read_text(encoding="utf-8"))
        if skipped:
            raise GenerateError(f"{name}: bad supplement lines: {skipped[:3]}")
        for kind, value in sup_rules:
            if covered_by(kind, value, suffix, exact):
                continue
            rules.append((kind, value))
            sup_keys.add(norm(kind, value))

    deduped = {norm(k, v): (k, v) for k, v in rules}
    final = sorted(deduped.values(), key=sort_key)
    # Count only rules that would be missing without the supplement.
    supplement_used = len({k for k in sup_keys if k not in src_keys})
    supplement_stale = len(sup_keys) - supplement_used
    if not final:
        raise GenerateError(f"{name}: produced no rules")
    if entry.get("no_ip") and any(k in ("IP-CIDR", "IP6-CIDR") for k, _ in final):
        raise GenerateError(f"{name}: IP rules are not allowed in this category")
    floor = entry.get("min_rules")
    if floor and len(final) < floor:
        raise GenerateError(f"{name}: only {len(final)} rules, below the floor of {floor}")

    meta = {"updated": now, "source": source}
    out_dir = ROOT / cfg["output"]
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{name}.list"

    if out_path.exists():
        old_header, old_body = split_header(out_path.read_text(encoding="utf-8"))
        old_body = [l for l in old_body if l.strip()]
        new_body = [f"{k},{v},{name}" for k, v in final]
        if old_body == new_body:
            meta["updated"] = next(
                (l.split(":", 1)[1].strip() for l in old_header if l.startswith("# UPDATED:")),
                now,
            )
            meta["source"] = next(
                (l.split(":", 1)[1].strip() for l in old_header if l.startswith("# SOURCE:")),
                meta["source"],
            )
        else:
            if len(new_body) < len(old_body) * MAX_SHRINK:
                raise GenerateError(
                    f"{name}: rule count dropped from {len(old_body)} to {len(new_body)}"
                )
            old_counts = {}
            for line in old_header:
                if line.startswith("# ") and ":" in line:
                    key, _, val = line[2:].partition(":")
                    if key in HEADER_ORDER and val.strip().isdigit():
                        old_counts[key] = int(val)
            new_counts: dict[str, int] = {}
            for kind, _ in final:
                new_counts[kind] = new_counts.get(kind, 0) + 1
            for kind, old_n in old_counts.items():
                if old_n >= 20 and new_counts.get(kind, 0) < old_n * MAX_SHRINK:
                    raise GenerateError(
                        f"{name}: {kind} dropped from {old_n} to {new_counts.get(kind, 0)}"
                    )

    text = render(name, final, cfg, meta)
    out_path.write_text(text, encoding="utf-8")
    total = verify(out_path, name)

    return {
        "name": name,
        "total": total,
        "from_source": before,
        "from_supplement": supplement_used,
        "supplement_stale": supplement_stale,
        "dropped_unsupported": len(dropped),
        "updated": meta["updated"],
        "path": out_path.relative_to(ROOT),
    }


def bootstrap_supplements(cfg: dict) -> None:
    """One-off: derive supplement/<Cat>.list from the previous rule set."""
    SUPPLEMENT_DIR.mkdir(parents=True, exist_ok=True)
    for entry in cfg["categories"]:
        boot = entry.get("bootstrap")
        if not boot:
            continue
        name = entry["name"]
        log(f"bootstrap {name} <- blackmatrix7/{boot['from']} ({boot['mode']})")
        text = fetch(BM7_RAW.format(cat=boot["from"]))
        old_rules, skipped = parse_rule_lines(text)
        if skipped:
            raise GenerateError(f"{name}: unparsable lines in old set: {skipped[:3]}")

        fresh: list[tuple[str, str]] = []
        for geo in entry.get("geosite", []):
            fresh += parse_classical(
                fetch(raw_url(cfg, f"{cfg['upstream']['geosite']}/{geo}.list"))
            )[0]
        for geo in entry.get("geoip", []):
            fresh += parse_geoip(fetch(raw_url(cfg, f"{cfg['upstream']['geoip']}/{geo}.list")))[0]
        exact = {v.lower() for k, v in fresh if k == "HOST"}
        suffix = {v.lower() for k, v in fresh if k == "HOST-SUFFIX"}

        keep: list[tuple[str, str]] = []
        for kind, value in old_rules:
            if boot["mode"] != "full" and covered_by(kind, value, suffix, exact):
                continue
            keep.append((kind, value))
        keep = sorted({norm(k, v): (k, v) for k, v in keep}.values(), key=sort_key)

        body = "\n".join(f"{k},{v},{name}" for k, v in keep)
        header = (
            f"# Supplement for {name}.\n"
            f"# Rules here are merged into {cfg['output']}/{name}.list on every build.\n"
            f"# Lines already covered by the generated source are dropped automatically;\n"
            f"# add a line here to keep a rule alive that the upstream source does not carry.\n"
        )
        path = SUPPLEMENT_DIR / f"{name}.list"
        path.write_text(header + body + "\n", encoding="utf-8")
        log(f"  kept {len(keep)} of {len(old_rules)} rules -> {path.name}")


def write_summary(rows: list[dict]) -> None:
    lines = [
        "# Rule sets",
        "",
        f"Generated {len(rows)} categories. Counts below are rules per file.",
        "",
    ]
    for row in rows:
        lines.append(
            f"- **{row['name']}**: {row['total']} rules "
            f"({row['from_source']} from upstream, {row['from_supplement']} from supplement, "
            f"{row['dropped_unsupported']} unsupported dropped) — updated {row['updated']}"
        )
    SUMMARY_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="regenerate supplement/ files from the previous rule set (one-off migration)",
    )
    args = parser.parse_args()

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    sha = upstream_sha(cfg)

    if args.bootstrap:
        bootstrap_supplements(cfg)
        log("bootstrap done; running a normal build")
        sha = upstream_sha(cfg)

    now = datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    failures = []
    for entry in cfg["categories"]:
        try:
            row = build_category(cfg, entry, sha, now)
        except GenerateError as exc:
            failures.append(str(exc))
            log(f"FAIL {entry['name']}: {exc}")
            continue
        rows.append(row)
        log(
            f"{row['name']:<10} {row['total']:>6} rules "
            f"(upstream {row['from_source']}, supplement {row['from_supplement']}, "
            f"dropped unsupported {row['dropped_unsupported']})"
        )

    if failures:
        raise GenerateError("; ".join(failures))

    write_summary(rows)
    log(f"wrote {len(rows)} files, upstream {cfg['upstream']['repo']}@{sha}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GenerateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
