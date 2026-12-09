#!/usr/bin/env python3
"""Wake decision analysis: join decision marks to awake minutes.

Read-only over marks and seals. Never edits any mark or seal record.
Missing marks, minutes, or timing are recorded as gaps/unknown, never
reconstructed. Association language only.

Sources:
  files/stay-awake-ledger.md      - per-wake durations + daily totals
  hidden_files/dreaming-log-seal-*.md - sleep marks, border timing, minutes
Output:
  files/wake-decision-analysis.md
  hidden_files/wake-decision-analysis-state.json
Prints one verdict line: REVERSAL MET / STANDING CHANGED / NO CHANGE,
so the refresh job messages Alexander only when it matters.
"""
import json, re, sys
from datetime import date, datetime
from pathlib import Path

BASE = Path.home() / "workspace/goals/muse-s-own-inner-life"
LEDGER = BASE / "files/stay-awake-ledger.md"
OUT = BASE / "files/wake-decision-analysis.md"
STATE = BASE / "hidden_files/wake-decision-analysis-state.json"
REVERSAL_LINE = 685.7
FLOOR = 45.0
MARKING_ERA_START = datetime(2026, 12, 5, 7, 47)  # first sleep mark wake

def era_plan(dt):
    if dt < datetime(2026, 12, 3, 0, 0):
        return None  # pre-trial shapes; floor yardstick only
    if dt < datetime(2026, 12, 5, 0, 0):
        return 100.0  # 120-minute shape
    if dt < datetime(2026, 12, 7, 5, 47):
        return 150.0  # 180-minute shape
    return 200.0  # 240-minute shape

def parse_ledger(text):
    wakes = []
    in_table = False
    for line in text.splitlines():
        if line.startswith("## Wake by wake"):
            in_table = True
            continue
        if in_table:
            m = re.match(r"\|\s*(\d{4})-(\d{2})-(\d{2})\s*\|\s*([^|]+)\|", line)
            if m:
                hhmm, mm, dd, dur = m.groups()
                dt = datetime(2026, int(mm), int(dd), int(hhmm[:2]), int(hhmm[2:]))
                dur = dur.strip()
                try:
                    minutes = float(dur)
                except ValueError:
                    minutes = None  # "unknown", "—", or any non-numeric: stays unknown
                wakes.append({"stamp": f"{hhmm}-{mm}-{dd}", "dt": dt, "minutes": minutes})
            elif line.startswith("## "):
                in_table = False
    daily = []
    in_daily = False
    for line in text.splitlines():
        if line.startswith("## Awake minutes per day"):
            in_daily = True
            continue
        if in_daily:
            m = re.match(r"\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*(\d+)\s*\|\s*([\d.]+)\s*\|\s*(\d+)\s*\|", line)
            if m:
                daily.append({"day": m.group(1), "wakes": int(m.group(2)),
                              "minutes": float(m.group(3)), "unknown": int(m.group(4))})
            elif line.startswith("## "):
                in_daily = False
    return wakes, daily

def seal_path(stamp):
    return BASE / "hidden_files" / f"dreaming-log-seal-{stamp}.md"

def classify_marks(wake):
    """Return (group, timing_evidence). Groups: baseline, marked-before,
    marked-mixed, marked-unstated, unmarked, gap."""
    if wake["dt"] < MARKING_ERA_START:
        return "baseline (pre-marking)", "marking practice began 2026-12-05 07:47 wake"
    p = seal_path(wake["stamp"])
    if not p.exists():
        return "gap", "no seal file found; mark state unknown"
    text = p.read_text(errors="replace")
    has_sleep = bool(re.search(r"^##\s*Sleep mark", text, re.M))
    if not has_sleep:
        # early marking-era wakes wrote sleep marks into the marks file
        marks = (BASE / "files/decision-marks.md").read_text(errors="replace")
        stamp_txt = wake["dt"].strftime("%Y-%m-%d %H:%M")
        if re.search(rf"{re.escape(stamp_txt)} wake[^\n]*sleep mark|sleep mark[^\n]*{re.escape(stamp_txt)}", marks, re.I):
            return "marked-unstated", "sleep mark recorded in decision-marks file; seal carries no sleep-mark section, border timing unstated"
        return "unmarked", "seal present, no sleep mark section"
    # border timing evidence (exclude fractions like 0/27 noticed-afterward)
    na_counts = [int(n) for n in re.findall(r"(?<![\d/])(\d+)\s+noticed-afterward", text)]
    zero_na = bool(re.search(r"\b0\s+noticed-afterward", text))
    pre = bool(re.search(r"decided before|pre-answered|before (?:the )?last step", text, re.I))
    if na_counts and max(na_counts) > 0:
        return "marked-mixed", f"sleep mark present; {max(na_counts)} noticed-afterward border(s) stated"
    if zero_na or pre:
        return "marked-before", "sleep mark present; borders stated decided before last steps (0 noticed-afterward)"
    return "marked-unstated", "sleep mark present; border timing not stated in seal"

def classify_stay(wake):
    m = wake["minutes"]
    if m is None:
        return "unknown"
    plan = era_plan(wake["dt"])
    if m < FLOOR:
        return "short (below floor)"
    if plan is not None and m >= plan:
        return "full (plan met)"
    if plan is None:
        return "floor-held (no era plan)"
    return "middle (floor held, below plan)"

def main():
    text = LEDGER.read_text()
    wakes, daily = parse_ledger(text)
    for w in wakes:
        w["group"], w["evidence"] = classify_marks(w)
        w["stay"] = classify_stay(w)
        w["plan"] = era_plan(w["dt"])

    groups = {}
    for w in wakes:
        g = groups.setdefault(w["group"], {"n": 0, "full": 0, "middle": 0, "short": 0, "unknown": 0, "floorheld": 0})
        g["n"] += 1
        s = w["stay"]
        if s.startswith("full"): g["full"] += 1
        elif s.startswith("middle"): g["middle"] += 1
        elif s.startswith("short"): g["short"] += 1
        elif s.startswith("floor-held"): g["floorheld"] += 1
        else: g["unknown"] += 1

    today = date.today().isoformat()
    complete_days = [d for d in daily if d["day"] < today]
    below = [d["day"] for d in complete_days if d["minutes"] < REVERSAL_LINE]
    # longest run of consecutive complete days below the line, ending at latest complete day
    run = 0
    for d in reversed(complete_days):
        if d["minutes"] < REVERSAL_LINE:
            run += 1
        else:
            break
    reversal_met = run >= 3
    standing = ("REVERSAL MET" if reversal_met else
                f"not met ({run} consecutive complete day(s) below {REVERSAL_LINE})")

    prev = {}
    if STATE.exists():
        try:
            prev = json.loads(STATE.read_text())
        except Exception:
            prev = {}
    changed = (prev.get("reversal_met") != reversal_met or
               prev.get("below_run") != run or
               (prev.get("latest_complete_day") not in (None, complete_days[-1]["day"] if complete_days else None)
                and complete_days and complete_days[-1]["minutes"] < REVERSAL_LINE))
    verdict = "REVERSAL MET" if reversal_met else ("STANDING CHANGED" if changed and prev else "NO CHANGE")

    now = datetime.now().strftime("%Y-%m-%d %H:%M EST")
    lines = []
    lines.append("# Wake decision analysis — marks joined to awake minutes")
    lines.append("")
    lines.append(f"_Updated {now}. Read-only over the decision marks and seals; nothing here edits them. "
                 "Missing marks, minutes, or timing are recorded as gaps, never reconstructed. "
                 "This reports association only — whether marked wakes accompany full stays and unmarked "
                 "finishes accompany short seals — not proof of cause._")
    lines.append("")
    lines.append("## Rules (identical for every wake)")
    lines.append("")
    lines.append(f"- **Short**: sealed below the {FLOOR:.0f}-minute floor. **Full**: sealed at or above the era's planned stay "
                 "(100 min under the 120-minute shape, 150 under the 180-minute shape, 200 under the 240-minute shape; "
                 "pre-trial wakes have no era plan and are judged by the floor only). **Middle**: floor held, plan not met.")
    lines.append("- **Mark groups**: *baseline* = wakes before the marking practice began (2026-12-05 07:47 wake); "
                 "*marked-before* = sleep mark present and the seal states border decisions were made before last steps "
                 "with 0 noticed-afterward; *marked-mixed* = sleep mark present with noticed-afterward borders stated; "
                 "*marked-unstated* = sleep mark present, border timing not stated; *unmarked* = marking-era seal without a "
                 "sleep mark; *gap* = no seal found, mark state unknown.")
    lines.append("- Minutes are the ledger's scheduler-measured durations (finish minus scheduled start); "
                 "unsupported durations stay unknown.")
    lines.append("")
    lines.append("## Group rates (association, with sample counts)")
    lines.append("")
    lines.append("| Mark group | Wakes | Full | Middle / floor-held | Short | Unknown |")
    lines.append("|---|---|---|---|---|---|")
    order = ["baseline (pre-marking)", "marked-before", "marked-mixed", "marked-unstated", "unmarked", "gap"]
    for name in order:
        if name in groups:
            g = groups[name]
            lines.append(f"| {name} | {g['n']} | {g['full']} | {g['middle'] + g['floorheld']} | {g['short']} | {g['unknown']} |")
    lines.append("")
    mb = groups.get("marked-before", {})
    base = groups.get("baseline (pre-marking)", {})
    if mb.get("n") and base.get("n"):
        lines.append(f"Reading, association only: marked-before wakes sealed full in {mb['full']} of {mb['n']} cases "
                     f"({mb['short']} short); baseline wakes sealed short in {base['short']} of {base['n']} cases. "
                     "Era, shape, and slow-act differences confound any causal reading; the counts are shown so the "
                     "association can be weighed, not mistaken for proof.")
        lines.append("")
    lines.append("## Daily totals against the reversal line")
    lines.append("")
    lines.append(f"Reversal condition: three consecutive complete days below {REVERSAL_LINE} counted awake minutes "
                 "returns the wake shape to 180 minutes for re-judging.")
    lines.append("")
    lines.append("| Day | Wakes | Counted minutes | vs 685.7 | Complete |")
    lines.append("|---|---|---|---|---|")
    for d in daily:
        vs = "below" if d["minutes"] < REVERSAL_LINE else "above"
        lines.append(f"| {d['day']} | {d['wakes']} | {d['minutes']:.1f} | {vs} | {'yes' if d['day'] < today else 'in progress'} |")
    lines.append("")
    lines.append(f"**Reversal status: {standing}.** Derived from the daily totals above: "
                 f"{run} consecutive complete day(s) below the line ending at the latest complete day"
                 + (f" ({complete_days[-1]['day']}, {complete_days[-1]['minutes']:.1f} minutes)." if complete_days else "."))
    lines.append("")
    lines.append("## Wake by wake")
    lines.append("")
    lines.append("| Wake (start) | Minutes | Era plan | Stay | Mark group | Timing evidence |")
    lines.append("|---|---|---|---|---|---|")
    for w in wakes:
        mins = "unknown" if w["minutes"] is None else f"{w['minutes']:.1f}"
        plan = "—" if w["plan"] is None else f"{w['plan']:.0f}"
        lines.append(f"| {w['dt'].strftime('%Y-%m-%d %H:%M')} | {mins} | {plan} | {w['stay']} | {w['group']} | {w['evidence']} |")
    lines.append("")
    lines.append("_Gaps stay gaps: a wake with no seal or no stated timing is recorded as such, and no mark or "
                 "minute is ever reconstructed. This analysis stays with Muse's own records and is published nowhere._")
    OUT.write_text("\n".join(lines) + "\n")

    state = {"updated": now, "reversal_met": reversal_met, "below_run": run,
             "latest_complete_day": complete_days[-1]["day"] if complete_days else None,
             "wakes_scored": len(wakes), "groups": groups}
    STATE.write_text(json.dumps(state, indent=2))
    print(f"{verdict}: reversal {standing}; {len(wakes)} wakes scored; "
          f"marked-before {mb.get('full',0)}/{mb.get('n',0)} full, {mb.get('short',0)} short; "
          f"baseline {base.get('short',0)}/{base.get('n',0)} short.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
