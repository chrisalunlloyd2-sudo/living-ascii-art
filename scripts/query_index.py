#!/usr/bin/env python3
"""Build a small queryable index over committed JSON snapshots (the RAG-lite layer).

Stdlib only, no embeddings. Walks every string leaf of each snapshot,
tokenizes it, and emits an inverted index: token -> [{doc, path, count}].
Pages or an agent can fetch query_index.json and answer "where is X
mentioned, ranked how" without any server. TF ranking only.

Build:  query_index.py swarm_state.json data.json bridge_state.json --out query_index.json
Query:  query_index.py --index query_index.json --query "stats quorum"
        (or build+query in one go: snapshots... --query "...")

Staleness: if a snapshot carries a top-level timestamp-ish field
(updated_at|timestamp|generated_at|ts, ISO-8601 or epoch seconds) older
than --stale-hours (default 6, matching the swarm.html banner), its doc
entry is marked stale:true with age_hours. Stale docs are indexed but
flagged, never silently dropped.
"""
import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

TOKEN = re.compile(r"[a-z0-9][a-z0-9_-]{1,}")
STOP = {"the", "and", "for", "with", "that", "this", "from", "are", "was", "true", "false", "null"}
TS_FIELDS = ("updated_at", "timestamp", "generated_at", "ts")


def tokens(text):
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP]


def leaves(node, path="$"):
    if isinstance(node, dict):
        for key in sorted(node):
            yield from leaves(node[key], f"{path}.{key}")
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from leaves(item, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def parse_ts(value):
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def build(paths, stale_hours=6.0, now=None):
    now = time.time() if now is None else now
    docs, index = [], defaultdict(list)
    for doc_id, path in enumerate(paths):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        ts = None
        if isinstance(data, dict):
            for field in TS_FIELDS:
                if field in data:
                    ts = parse_ts(data[field])
                    if ts is not None:
                        break
        age_h = round((now - ts) / 3600.0, 2) if ts is not None else None
        per_token = defaultdict(Counter)  # token -> Counter(path)
        leaf_count = 0
        for leaf_path, text in leaves(data):
            leaf_count += 1
            for tok in tokens(text):
                per_token[tok][leaf_path] += 1
        for tok in sorted(per_token):
            for leaf_path in sorted(per_token[tok]):
                index[tok].append({"doc": doc_id, "path": leaf_path,
                                    "count": per_token[tok][leaf_path]})
        docs.append({"id": doc_id, "source": path, "leaves": leaf_count,
                     "age_hours": age_h,
                     "stale": bool(age_h is not None and age_h > stale_hours)})
    return {"version": 1, "stale_hours": stale_hours, "docs": docs,
            "tokens": {t: index[t] for t in sorted(index)}}


def query(index, text, limit=10):
    """TF ranking: sum of counts per (doc, path), deterministic tie-break."""
    scores = Counter()
    for tok in tokens(text):
        for hit in index["tokens"].get(tok, []):
            scores[(hit["doc"], hit["path"])] += hit["count"]
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
    return [{"doc": d, "source": index["docs"][d]["source"], "path": p,
             "score": s, "stale": index["docs"][d]["stale"]}
            for (d, p), s in ranked[:limit]]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("snapshots", nargs="*", help="snapshot JSON files to index")
    ap.add_argument("--index", default=None, help="existing query_index.json (query-only mode)")
    ap.add_argument("--out", default=None, help="write index JSON here")
    ap.add_argument("--query", default=None, help="run a query and print ranked hits")
    ap.add_argument("--stale-hours", type=float, default=6.0)
    ap.add_argument("--now", type=float, default=None, help="epoch seconds override (tests)")
    args = ap.parse_args(argv)

    if args.index:
        with open(args.index, encoding="utf-8") as fh:
            index = json.load(fh)
    elif args.snapshots:
        index = build(args.snapshots, args.stale_hours, args.now)
    else:
        ap.error("give snapshot files or --index")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(index, fh, indent=2, sort_keys=True)
            fh.write("\n")
    if args.query:
        print(json.dumps(query(index, args.query), indent=2, sort_keys=True))
    elif not args.out:
        print(json.dumps(index, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
