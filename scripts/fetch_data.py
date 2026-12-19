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
import urllib.request

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("fetch_data")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

UA = {"User-Agent": "living-ascii-art fetch_data (honest feeds, no fabrication)"}


def _get_json(url, timeout=10):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_headlines(limit=8):
    """Real tech headlines from the Hacker News API (free, no key).

    Returns [{title, link}] for top stories that have a URL. Any failure
    returns [] — honest empty, never fabricated (the 12-13 rule).
    """
    try:
        ids = _get_json("https://hacker-news.firebaseio.com/v0/topstories.json")
        out = []
        for sid in ids[:30]:
            if len(out) >= limit:
                break
            try:
                item = _get_json("https://hacker-news.firebaseio.com/v0/item/%d.json" % sid)
            except Exception:
                continue
            if not item or item.get("dead") or item.get("deleted"):
                continue
            title = (item.get("title") or "").strip()
            url = item.get("url") or ("https://news.ycombinator.com/item?id=%d" % sid)
            if title:
                out.append({"title": title, "link": url})
        return out
    except Exception as e:
        logger.warning("headlines fetch failed: %s", e)
        return []


WMO_LABELS = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Rime fog", 51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle", 61: "Light rain", 63: "Rain",
    65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain", 71: "Light snow",
    73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Light showers",
    81: "Showers", 82: "Violent showers", 85: "Snow showers", 86: "Snow showers",
    95: "Thunderstorm", 96: "Thunderstorm + hail", 99: "Thunderstorm + hail",
}


def fetch_weather():
    """Edmonton weather. Primary: wttr.in (no key). Fallback: Open-Meteo
    (no key; was 429ing the sandbox egress 2026-12-19). None on failure."""
    try:
        w = _get_json("https://wttr.in/Edmonton?format=j1")
        cur = w["current_condition"][0]
        days = []
        for day in w.get("weather", [])[:4]:
            label = "—"
            hourly = day.get("hourly", [])
            if hourly:
                label = hourly[len(hourly) // 2]["weatherDesc"][0]["value"]
            days.append({
                "date": day["date"],
                "label": label,
                "high": float(day["maxtempC"]),
                "low": float(day["mintempC"]),
            })
        return {
            "place": "Edmonton, AB",
            "now_c": float(cur["temp_C"]),
            "label": cur["weatherDesc"][0]["value"],
            "wind_kmh": float(cur["windspeedKmph"]),
            "days": days,
            "source": "wttr.in",
        }
    except Exception as e:
        logger.warning("wttr.in weather failed: %s", e)
    try:
        w = _get_json(
            "https://api.open-meteo.com/v1/forecast?latitude=53.5461&longitude=-113.4938"
            "&current=temperature_2m,weather_code,wind_speed_10m"
            "&daily=temperature_2m_max,temperature_2m_min,weather_code"
            "&timezone=America%2FEdmonton&forecast_days=4")
        cur = w.get("current", {})
        daily = w.get("daily", {})
        days = []
        for i, d in enumerate(daily.get("time", [])[:4]):
            days.append({
                "date": d,
                "label": WMO_LABELS.get(daily["weather_code"][i], "—"),
                "high": daily["temperature_2m_max"][i],
                "low": daily["temperature_2m_min"][i],
            })
        return {
            "place": "Edmonton, AB",
            "now_c": cur.get("temperature_2m"),
            "label": WMO_LABELS.get(cur.get("weather_code"), "—"),
            "wind_kmh": cur.get("wind_speed_10m"),
            "days": days,
            "source": "Open-Meteo",
        }
    except Exception as e:
        logger.warning("weather fetch failed: %s", e)
        return None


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
        # 12-19: headlines + weather are REAL feeds again (Hacker News API,
        # Open-Meteo Edmonton) — fetched live at build time, honest empty
        # on failure. repos/next_steps stay empty (no real source wired).
        "headlines": fetch_headlines(),
        "weather": fetch_weather(),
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
