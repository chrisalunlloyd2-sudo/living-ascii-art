#!/usr/bin/env python3
"""Rewritten 12-13: offsite swarm watchdog build for data.json.

Drops the fabricated news/repos/next-steps feeds (they were hard-coded fiction,
burning Actions compute to lie). Now: real content (reviews, walkthroughs,
forums scaffold) + live swarm status derived from swarm_state.json, which the
local swarm courier pushes to this repo. Writes data.json only when bytes
change -> no commit spam, Actions stays green.
"""
import json
import os
import logging
import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("fetch_data")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_reviews():
    """Scan reviews/*.md, parse YAML-like frontmatter, and return review list."""
    reviews_dir = os.path.join(BASE_DIR, "reviews")
    reviews = []
    if not os.path.isdir(reviews_dir):
        return reviews
    for filename in sorted(os.listdir(reviews_dir)):
        if not filename.endswith(".md") or filename == "review-template.md":
            continue
        filepath = os.path.join(reviews_dir, filename)
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            if not content.startswith("---"):
                continue
            _, frontmatter, body = content.split("---", 2)
            meta = {}
            for line in frontmatter.strip().splitlines():
                if ":" in line:
                    key, val = line.split(":", 1)
                    key = key.strip()
                    val = val.strip().strip('"')
                    if val.startswith("[") and val.endswith("]"):
                        val = [v.strip().strip('"') for v in val[1:-1].split(",") if v.strip()]
                    elif key in ("rating",):
                        try:
                            val = float(val)
                        except ValueError:
                            pass
                    meta[key] = val
            meta["slug"] = filename.replace(".md", "")
            meta["body"] = body.strip()
            reviews.append(meta)
        except Exception as e:
            logger.warning("Could not parse review %s: %s", filename, e)
    return reviews


def load_swarm_state():
    """Read the courier-pushed swarm snapshot; report staleness honestly."""
    path = os.path.join(BASE_DIR, "swarm_state.json")
    if not os.path.exists(path):
        return {"view": "swarm.html", "data": "swarm_state.json", "status": "missing",
                "note": "courier has not pushed a snapshot yet"}
    try:
        with open(path, "r", encoding="utf-8") as f:
            snap = json.load(f)
    except Exception as e:
        return {"view": "swarm.html", "data": "swarm_state.json", "status": "corrupt",
                "note": "snapshot unreadable: %s" % e}
    try:
        gen = datetime.datetime.fromisoformat(str(snap["generated_utc"]).replace("Z", "+00:00"))
        age_min = int((datetime.datetime.now(datetime.timezone.utc) - gen).total_seconds() // 60)
    except Exception:
        age_min = -1
    return {
        "view": "swarm.html",
        "data": "swarm_state.json",
        "schema": snap.get("schema"),
        # NOTE 12-13: no volatile fields (age_min/generated_utc) here — data.json
        # is byte-compared upstream to prevent commit spam; live age lives in
        # swarm_state.json which the page fetches directly.
        "status": "live" if 0 <= age_min <= 45 else "stale",
        "counts": snap.get("counts", {}),
        "courier": snap.get("courier", {}).get("name"),
    }


def load_cached_data():
    about = {
        "title": "Aegis Foundry — Living ASCII Dashboard",
        "description": "A sovereign, auto-updating terminal-style dashboard. The Living ASCII page is repurposed: the interactive swarm view (swarm.html) renders the Viper swarm live — vital services, quorum seats, and training blocks the swarm builds for the page itself.",
        "features": [
            "Interactive swarm view at swarm.html (auto-refreshing)",
            "Live swarm feed: swarm_state.json pushed by the swarm courier every 15 min",
            "Training regime blocks: probes, proofs, hardens, landings built by the swarm",
            "Actions doubles as an offsite watchdog: red run = swarm courier stalled",
            "Curated technical walkthroughs (desktop + terminal + FAQ style)",
            "Forum scaffold with localStorage post persistence"
        ],
        "tech_stack": [
            "GitHub Pages",
            "Vanilla JavaScript",
            "Python 3 data generator (watchdog build)",
            "GitHub Actions cron watchdog",
            "Local swarm courier (pushes swarm_state.json)"
        ],
        "links": {
            "Source code": "https://github.com/chrisalunlloyd2-sudo/living-ascii-art",
            "Interactive swarm view": "https://chrisalunlloyd2-sudo.github.io/living-ascii-art/swarm.html",
            "Walkthroughs guide": "https://github.com/chrisalunlloyd2-sudo/living-ascii-art/blob/main/WALKTHROUGHS.md"
        },
    }

    contact = {
        "title": "Contact",
        "note": "Questions, ideas, or broken walkthroughs? Reach out directly.",
        "email": "chrisalunlloyd2@gmail.com",
        "github": "https://github.com/chrisalunlloyd2-sudo"
    }

    forums = {
        "categories": [
            {"id": "general", "title": "General Discussion", "description": "Open forum for questions, ideas, and project chatter.", "posts": []},
            {"id": "walkthroughs", "title": "Walkthrough Requests", "description": "Suggest new walkthroughs or corrections.", "posts": []},
            {"id": "showcase", "title": "Showcase", "description": "Share things built with these guides.", "posts": []}
        ]
    }

    return {
        # fabricated feeds removed 12-13: headlines/repos/next_steps/
        # incomplete_tasks/email_updates were hard-coded fiction.
        # Keys kept (empty, honest) so the foundry UI renders without KeyError.
        "headlines": [],
        "repos": [],
        "next_steps": [],
        "incomplete_tasks": [],
        "email_updates": [],
        "about": about,
        "contact": contact,
        "forums": forums,
        "reviews": load_reviews(),
        "swarm": load_swarm_state()
    }
    # NOTE 12-13: no build-time timestamp here — data.json must be byte-stable
    # across runs or the Actions commit guard can never prevent commit spam.
    # "timestamp" is set below only when the body actually changed.


if __name__ == "__main__":
    report = load_cached_data()
    output_path = os.path.join(BASE_DIR, "data.json")

    # === PRESERVE STATIC FIELDS ===
    static_fields = {}
    if os.path.exists(output_path):
        try:
            with open(output_path, "r", encoding="utf-8") as f:
                old = json.load(f)
                # walkthroughs live in data.json (static content): preserve
                for key in ["title", "tagline", "metrics", "seo", "daily_flex", "workflow_cards", "walkthroughs"]:
                    if key in old:
                        static_fields[key] = old[key]
        except Exception as e:
            logger.warning("Could not preserve static fields: %s", e)

    report["title"] = static_fields.get("title", report.get("title", "Aegis Foundry Launchpad"))
    report["tagline"] = static_fields.get("tagline", report.get("tagline", ""))
    report["metrics"] = static_fields.get("metrics", report.get("metrics", {}))
    report["seo"] = static_fields.get("seo", report.get("seo", {}))
    report["workflow_cards"] = static_fields.get("workflow_cards", report.get("workflow_cards", []))
    report["walkthroughs"] = static_fields.get("walkthroughs", report.get("walkthroughs", []))

    # LOCK-IN: the flex is ALWAYS the programmatic stats board (won vote
    # daily-flex-mc-1: stats 3, hex_swirl 2) — never a static sine wave.
    dflex = static_fields.get("daily_flex") or report.get("daily_flex", {})
    dflex["type"] = "stats"
    dflex["date"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    dflex["title"] = "Kernel // Live Stats Board"
    dflex["description"] = ("Programmatic flex: live BDI-FSM fleet stats rendered as ASCII, "
                            "pulled from the real agent state. No static sine wave - this board "
                            "reads what the fleet actually did.")
    dflex["seed"] = int(datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d"))
    dflex["vote_options"] = ["ascii_sine", "fractal_tree", "matrix_rain", "spiral_galaxy", "stats",
                             "hex_swirl", "grid_pulse", "boids"]
    report["daily_flex"] = dflex

    # keep metrics in sync
    if "metrics" in report:
        report["metrics"]["cards_count"] = len(report.get("workflow_cards", []))
        report["metrics"].pop("last_watchdog_pass", None)  # 12-13: per-run churn field, removed
        report["metrics"]["swarm_status"] = report["swarm"]["status"]

    body = json.dumps(report, indent=2) + "\n"
    if os.path.exists(output_path):
        try:
            with open(output_path, "r", encoding="utf-8") as f:
                old = json.load(f)
            old.pop("timestamp", None)  # 12-13: compare body only, timestamp = last-change time
            if json.dumps(old, indent=2) + "\n" == body:
                logger.info("data.json unchanged - no write, no commit")
                raise SystemExit(0)
        except SystemExit:
            raise
        except Exception:
            pass
    report["timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    payload = json.dumps(report, indent=2) + "\n"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(payload)
    logger.info("data.json written: swarm=%s", report["swarm"]["status"])
