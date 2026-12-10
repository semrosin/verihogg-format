"""Store formatter snapshots and support changes."""

import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")) + "\n", encoding="utf-8")


def config_id(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


REPORT_METRICS = {
    "passed": "Passed",
    "warning": "With warnings",
    "failed": "Failed",
    "warning_occurrences": "Warning occurrences",
}

CST_VERIFIED = re.compile(
    r"^[ \t]*(?:<pre>)?CST verification passed(?:</pre>)?[ \t]*$", re.MULTILINE
)


def make_snapshot(tests, sha, subject, date, config):
    constructs = defaultdict(set)
    unsupported_tokens = defaultdict(set)
    passed = set()
    verified = set()
    statuses = Counter()
    warning_occurrences = 0
    for test in tests:
        statuses[test.status] += 1
        warning_occurrences += sum(test.keys.values())
        for key in test.keys:
            category, _, name = key.partition(":")
            if category == "construct":
                constructs[name].add(test.logpath)
            elif category == "token":
                unsupported_tokens[name].add(test.logpath)
        if (test.status not in {"passed", "warning"} or test.logfile is None or test.unparsed
                or (test.status == "warning") != bool(test.keys)):
            continue
        if not CST_VERIFIED.search(test.logfile.read_text(encoding="utf-8", errors="replace")):
            continue
        verified.add(test.logpath)
        if test.status == "passed":
            passed.add(test.logpath)

    return {
        "sha": sha, "subject": subject, "date": date,
        "config": config, "config_id": config_id(config),
        "constructs": {name: sorted(witnesses) for name, witnesses in constructs.items()},
        "unsupported_tokens": {
            name: sorted(witnesses) for name, witnesses in unsupported_tokens.items()
        },
        "passed": sorted(passed), "verified": sorted(verified),
        "report_metrics": {
            "passed": statuses["passed"],
            "warning": statuses["warning"],
            "failed": statuses["failed"],
            "warning_occurrences": warning_occurrences,
        },
    }


def comparable_witnesses(snapshot, other):
    # A missing field in an older snapshot represents missing evidence.
    if "unsupported_tokens" not in snapshot or "unsupported_tokens" not in other:
        return snapshot["constructs"]
    return {
        **snapshot["constructs"],
        **{f"unsupported token kind {name}": tests
           for name, tests in snapshot["unsupported_tokens"].items()},
    }


def compare(before, after):
    verified = set(before.get("verified", before["passed"])) & set(after.get("verified", after["passed"]))

    def resolved(old_witnesses, new_witnesses, comparable_tests):
        return sorted(
            name for name, witnesses in old_witnesses.items()
            if witnesses and name not in new_witnesses and comparable_tests.issuperset(witnesses)
        )

    before_witnesses = comparable_witnesses(before, after)
    after_witnesses = comparable_witnesses(after, before)
    # Recovery on the earlier run may have hidden a later warning in the same file.
    previously_clean = verified.intersection(before["passed"])
    return (
        resolved(before_witnesses, after_witnesses, verified),
        resolved(after_witnesses, before_witnesses, previously_clean),
    )


def construct_changes(before, after):
    added, lost = compare(before, after)
    before_constructs = set(comparable_witnesses(before, after))
    after_constructs = set(comparable_witnesses(after, before))
    return {
        "added": added,
        "lost": lost,
        "diagnostics_removed": sorted(before_constructs - after_constructs - set(added)),
        "diagnostics_added": sorted(after_constructs - before_constructs - set(lost)),
    }


def snapshot_path(archive, run):
    sha, config_id = run["sha"], run["config_id"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or not re.fullmatch(r"[0-9a-f]{64}", config_id):
        raise ValueError("Invalid snapshot identity")
    return archive / "snapshots" / sha / (config_id + ".json")


def load_history(archive):
    path = archive / "history.json"
    if not path.exists():
        return {"version": 1, "runs": []}
    history = read_json(path)
    if history["version"] != 1:
        raise ValueError(f"Unsupported history version in {path}")
    return history


def read_history(archive):
    return load_history(archive)["runs"]


def archived_construct_changes(archive, run):
    if not run["baseline"] and run["base_sha"]:
        before_path = snapshot_path(archive, {**run, "sha": run["base_sha"]})
        after_path = snapshot_path(archive, run)
        if before_path.is_file() and after_path.is_file():
            return construct_changes(read_json(before_path), read_json(after_path))
    return {key: [] for key in ("added", "lost", "diagnostics_removed", "diagnostics_added")}


def run_entry(current, previous, distance):
    comparable = previous is not None and previous["config_id"] == current["config_id"]
    entry = {
        **{key: current[key] for key in ("sha", "date", "subject", "config_id")},
        "base_sha": previous["sha"] if previous else None,
        "commit_count": distance, "baseline": not comparable, "added": [], "lost": [],
    }
    if "repository" in current:
        entry["repository"] = current["repository"]
    if comparable:
        entry.update(construct_changes(previous, current))
        if "report_metrics" in current and "report_metrics" in previous:
            entry["report_deltas"] = {
                name: current["report_metrics"][name] - previous["report_metrics"][name]
                for name in REPORT_METRICS
                if name in current["report_metrics"] and name in previous["report_metrics"]
            }
    return entry


def record(archive, current, distance):
    history = load_history(archive)
    runs = history["runs"]
    path = snapshot_path(archive, current)
    if path.exists():
        return False

    previous = read_json(snapshot_path(archive, runs[-1])) if runs else None
    runs.append(run_entry(current, previous, distance))
    write_json(path, current)
    write_json(archive / "history.json", history)
    return True


def backfill(archive, commits, snapshots):
    if archive.exists() and any(archive.iterdir()):
        raise ValueError(f"Backfill output must be empty: {archive}")

    history = {"version": 1, "runs": [], "backfill": []}
    previous = None
    previous_index = None
    for index, commit in enumerate(commits):
        entry = dict(commit)
        history["backfill"].append(entry)
        sha = commit["sha"]
        current = snapshots.get(sha)
        if current is not None and not commit.get("before_diagnostics"):
            distance = index - previous_index if previous is not None else None
            history["runs"].append(run_entry(current, previous, distance))
            write_json(snapshot_path(archive, current), current)
            previous, previous_index = current, index
        if "merged" in commit:
            entry["merged"] = []
            for merged in commit["merged"]:
                side = snapshots.get(merged["sha"])
                if side is not None:
                    parent = snapshots.get(merged["parent"])
                    merged = {**merged, "run": run_entry(side, parent, 1)}
                    write_json(snapshot_path(archive, side), side)
                entry["merged"].append(merged)
    write_json(archive / "history.json", history)


def commit_distance(formatter, base, sha):
    if base == sha:
        return 0
    # Both tested commits came from main. A stale rerun must not append a backwards comparison.
    for distance, commit in enumerate(subprocess.check_output(
        ["git", "-C", formatter, "rev-list", "--first-parent", sha], text=True
    ).splitlines()):
        if commit == base:
            return distance
    raise ValueError(f"Archived commit {base} is outside the first-parent history of {sha}")
