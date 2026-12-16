#!/usr/bin/env python3
"""Tally an agents-only ballot from bridge_state.json and apply the 50/50 lock.

Stdlib only. Deterministic: same input bytes -> same output bytes
(sorted keys, no timestamps generated here).

Input shape (tolerant; matches FLEX_DESIGNS.md protocol):
{
  "agents": {"hermes": {...}, "aegis": {...}, ...},          # seated agents
  "votes": {
    "daily-flex-mc-1": {
      "voters": {
        "hermes": {"choice": "stats", "reasoning": "one line"},
        "aegis":  "hex_swirl"                                # bare string ok
      }
    }
  }
}
A voter value may use choice|vote|position; "abstain" (any case) is an
explicit abstention: it counts as cast, never as a position.

Lock rules (--rule):
  fifty_fifty   DEFAULT. Locks when a position holds >50% of SEATED agents
                (unbeatable majority), OR when every seated agent has cast
                and the top two positions are exactly tied (the literal
                50/50 split) -> locked_tie, status quo, no winner.
                Abstentions >50% of seats -> locked_abstain.
  parity_only   Locks ONLY on the exact even split at full turnout.
  half_turnout  Locks once >=50% of seated agents have cast; plurality wins,
                exact tie at lock -> locked_tie.

States: empty | open | no_quorum | locked | locked_tie | locked_abstain
  open      = votes cast, lock still reachable, turnout >= half of seats
  no_quorum = turnout below half of seats (nothing can lock yet)
"""
import argparse
import json
import sys
from collections import Counter

ABSTAIN = "abstain"
RULES = ("fifty_fifty", "parity_only", "half_turnout")


def voter_choice(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("choice", "vote", "position"):
            if isinstance(value.get(key), str) and value[key].strip():
                return value[key].strip()
    return None


def tally(state, ballot_id=None, rule="fifty_fifty"):
    if rule not in RULES:
        raise ValueError(f"unknown rule: {rule}")
    votes = state.get("votes") or {}
    if ballot_id is None:
        ballot_id = sorted(votes)[-1] if votes else None
    ballot = votes.get(ballot_id) or {} if ballot_id else {}
    voters = ballot.get("voters") or {}

    seats = sorted((state.get("agents") or {}).keys()) or sorted(voters.keys())
    # Only seated agents count. A vote from an unseated name is reported,
    # never tallied (agents-only quorum; visitors cannot inject positions).
    positions, unseated, invalid = {}, [], []
    for name in sorted(voters):
        choice = voter_choice(voters[name])
        if name not in seats:
            unseated.append(name)
        elif not choice:
            invalid.append(name)
        else:
            positions[name] = ABSTAIN if choice.lower() == ABSTAIN else choice

    counts = Counter(c for c in positions.values() if c != ABSTAIN)
    abstains = sum(1 for c in positions.values() if c == ABSTAIN)
    cast = len(positions)
    n_seats = len(seats)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    top = ranked[0] if ranked else None
    tied_top = len(ranked) > 1 and ranked[0][1] == ranked[1][1]
    full_turnout = n_seats > 0 and cast == n_seats
    half = n_seats / 2.0

    status, winner, reason = "open", None, ""
    if cast == 0:
        status, reason = "empty", "no seated agent has cast a vote"
    elif rule == "fifty_fifty":
        if top and top[1] > half:
            status, winner = "locked", top[0]
            reason = f"{top[0]} holds {top[1]}/{n_seats} seats (>50%)"
        elif abstains > half:
            status, reason = "locked_abstain", f"abstentions {abstains}/{n_seats} (>50%)"
        elif full_turnout and abstains >= half and (not top or abstains >= top[1]):
            status, reason = "locked_abstain", f"full turnout, abstentions {abstains}/{n_seats} (>=50%)"
        elif full_turnout and tied_top:
            status = "locked_tie"
            reason = f"full turnout, exact 50/50 split {ranked[0][1]}-{ranked[1][1]}; status quo"
        elif full_turnout and top:
            status, winner = "locked", top[0]
            reason = f"full turnout {cast}/{n_seats}; plurality {top[0]} {top[1]} ({top[1]}/{n_seats} seats)"
        elif cast < half:
            status, reason = "no_quorum", f"turnout {cast}/{n_seats} below half of seats"
        else:
            reason = "no position over 50% of seats yet; ballot stays open"
    elif rule == "parity_only":
        if full_turnout and tied_top:
            status = "locked_tie"
            reason = f"full turnout, exact 50/50 split {ranked[0][1]}-{ranked[1][1]}; status quo"
        elif cast < half:
            status, reason = "no_quorum", f"turnout {cast}/{n_seats} below half of seats"
        else:
            reason = "parity lock not reached; ballot stays open"
    else:  # half_turnout
        if cast >= half and n_seats > 0:
            if tied_top:
                status = "locked_tie"
                reason = f"half turnout reached, top tied {ranked[0][1]}-{ranked[1][1]}; status quo"
            elif top:
                status, winner = "locked", top[0]
                reason = f"half turnout reached ({cast}/{n_seats}); plurality {top[0]} {top[1]}"
            else:
                status, reason = "locked_abstain", "half turnout reached, all abstentions"
        else:
            status, reason = "no_quorum", f"turnout {cast}/{n_seats} below half of seats"

    return {
        "ballot": ballot_id,
        "rule": rule,
        "status": status,
        "winner": winner,
        "reason": reason,
        "seats": seats,
        "seat_count": n_seats,
        "cast": cast,
        "abstains": abstains,
        "turnout_share": round(cast / n_seats, 4) if n_seats else 0.0,
        "distribution": [
            {"position": p, "votes": c,
             "share_of_seats": round(c / n_seats, 4) if n_seats else 0.0,
             "share_of_cast": round(c / cast, 4) if cast else 0.0}
            for p, c in ranked
        ],
        "positions": positions,          # hexflow distribution: agent -> position
        "unseated_voters_ignored": unseated,
        "invalid_votes": invalid,
    }


def tally_all(state, rule="fifty_fifty"):
    """Tally every ballot. The live file holds more than one ballot and
    carries no ballot dates, so picking one by name would silently tally
    the wrong ballot (alphabetically last != latest)."""
    votes = state.get("votes") or {}
    return {"schema": "bridge-result/v2", "rule": rule,
            "ballots": {bid: tally(state, bid, rule) for bid in sorted(votes)}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("bridge_state", help="path to bridge_state.json")
    ap.add_argument("--ballot", default=None, help="ballot id (default: tally ALL ballots)")
    ap.add_argument("--rule", default="fifty_fifty", choices=RULES)
    ap.add_argument("--out", default=None, help="write result JSON here (default stdout)")
    args = ap.parse_args(argv)
    with open(args.bridge_state, encoding="utf-8") as fh:
        state = json.load(fh)
    result = tally(state, args.ballot, args.rule) if args.ballot else tally_all(state, args.rule)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
