"""Derive path-lock concurrency and select a compatible queue of box transfers."""
from collections import defaultdict

from . import diagnostics as diag, inventory as fields


REQUIRED = ("origin", "at", "minutes", "concurrency")
OPTIONAL = ("limit",)
ASSET = ("id", "origin", "corridors", "duration", "ready_at", "deadline", "priority", "boxes")
MEASURED = ("event", "task", "corridors", "start_at", "end_at", "boxes")


def asset(data):
    fields.fields(data, ASSET)
    ready, deadline = fields.interval(data, "ready_at", "deadline")
    duration = fields.number(data["duration"], "duration", 30, 7200)
    if ready + duration > deadline:
        raise ValueError("Transfer cannot fit its own operating window")
    return {"id": fields.token(data["id"], "id"), "origin": fields.token(data["origin"], "origin"),
            "corridors": fields.tags(data["corridors"], "corridors", 8), "ready_at": ready, "deadline": deadline,
            "duration": duration, "priority": fields.number(data["priority"], "priority", 1, 15),
            "boxes": fields.number(data["boxes"], "boxes", 1, 40)}


def measurement(data):
    fields.fields(data, MEASURED)
    left, right = fields.interval(data)
    return {"event": fields.token(data["event"], "event"), "task": fields.token(data["task"], "task"),
            "corridors": fields.tags(data["corridors"], "corridors", 8), "start_at": left, "end_at": right,
            "boxes": fields.number(data["boxes"], "boxes", 0, 100)}


def peaks(intervals):
    times = defaultdict(lambda: [set(), set()])
    for start, end, event in intervals:
        times[start][0].add(event)
        times[end][1].add(event)
    active, higher = set(), []
    for at, (arrive, leave) in sorted(times.items()):
        active.difference_update(leave)
        active.update(arrive)
        if len(active) > len(higher):
            first = at
            higher = sorted(active)
    return (first, higher) if higher else (None, [])


def analyze(catalog, rows):
    issues, across = [], defaultdict(list)
    handled = defaultdict(int)
    for row in rows:
        event = row["event"]
        task = catalog.get(row["task"])
        if task is None:
            issues.append(diag.finding("unknown_move", event, 1, {"task": row["task"]}))
        else:
            if row["corridors"] != task["corridors"]:
                wrong = set(row["corridors"]) ^ set(task["corridors"])
                issues.append(diag.finding("route_order", event, max(1, len(wrong)), {"observed": row["corridors"], "authorized": task["corridors"]}))
            overtime = max(0, row["end_at"] - task["deadline"]) + max(0, task["ready_at"] - row["start_at"])
            if overtime:
                issues.append(diag.finding("transfer_window", event, overtime, {"deadline": task["deadline"], "ready_at": task["ready_at"]}))
            handled[row["task"]] += row["boxes"]
        for corridor in row["corridors"]:
            across[corridor].append((row["start_at"], row["end_at"], event))
    for corridor, intervals in across.items():
        first, highest = peaks(intervals)
        if len(highest) > 1:
            issues.append(diag.finding("path_lock_capacity", corridor, len(highest) - 1, {"peak_at": first, "events": highest}))
    for task, count in handled.items():
        if count > catalog[task]["boxes"]:
            issues.append(diag.finding("box_conservation", task, count - catalog[task]["boxes"], {"boxes": count, "expected": catalog[task]["boxes"]}))
    return issues


def query(data):
    return {"origin": fields.token(data["origin"], "origin"), "at": fields.timestamp(data["at"], "at"),
            "minutes": fields.number(data["minutes"], "minutes", 1, 120),
            "concurrency": fields.number(data["concurrency"], "concurrency", 1, 4),
            "limit": fields.number(data.get("limit", 4), "limit", 1, 8)}


def prioritize(catalog, rows, request, at):
    left = max(request["at"], at)
    deadline = left + request["minutes"] * 60
    done = defaultdict(int)
    booked = defaultdict(list)
    for row in rows:
        done[row["task"]] += row["boxes"]
        for corridor in row["corridors"]:
            booked[corridor].append((row["start_at"], row["end_at"]))
    eligible = []
    for task in catalog.values():
        missing = task["boxes"] - done[task["id"]]
        start = max(left, task["ready_at"])
        end = start + task["duration"]
        if task["origin"] != request["origin"] or missing <= 0 or end > min(deadline, task["deadline"]):
            continue
        lanes = set(task["corridors"])
        if any(a < end and start < b for corridor in lanes for a, b in booked[corridor]):
            continue
        urgency = max(0, 90 - (task["deadline"] - end) // 60)
        score = task["priority"] * 10 + urgency + missing
        eligible.append({"task": task["id"], "corridors": task["corridors"], "boxes": missing,
                         "start_at": start, "end_at": end, "score": score})
    return sorted(eligible, key=lambda item: (-item["score"], item["end_at"], item["task"]))[:24]


def rank(catalog, rows, request, at):
    relevant = prioritize(catalog, rows, request, at)

    def choose(offset, taken):
        if offset == len(relevant) or len(taken) == request["concurrency"]:
            return [(sum(relevant[index]["score"] for index in taken), taken)] if taken else []
        current = relevant[offset]
        options = choose(offset + 1, taken)
        shared_path = any(set(current["corridors"]) & set(relevant[index]["corridors"]) and
                          current["start_at"] < relevant[index]["end_at"] and relevant[index]["start_at"] < current["end_at"]
                          for index in taken)
        intervals = [(relevant[i]["start_at"], relevant[i]["end_at"], relevant[i]["task"]) for i in taken]
        intervals.append((current["start_at"], current["end_at"], current["task"]))
        _, simultaneous = peaks(intervals)
        if not shared_path and len(simultaneous) <= request["concurrency"]:
            options = options + choose(offset + 1, (*taken, offset))
        return sorted(options, key=lambda item: (-item[0], item[1]))[:request["limit"]]

    output = []
    for score, use in choose(0, ()):
        ordered = sorted((relevant[index] for index in use), key=lambda item: (item["start_at"], -item["score"], item["task"]))
        output.append({"id": "+".join(row["task"] for row in ordered), "score": score, "pick_order": ordered,
                       "release_until": ordered[0]["start_at"]})
    return output


def corridor_load(db, data):
    fields.fields(data, ("stream", "corridor"))
    from . import observations
    frame = observations.current_version(db, fields.token(data["stream"], "stream"))
    corridor = fields.token(data["corridor"], "corridor").lower()
    moves = [(row["start_at"], row["end_at"], row["event"]) for row in frame.rows if corridor in row["corridors"]]
    at, concurrent = peaks(moves)
    return frame.describe() | {"corridor": corridor, "peak_at": at, "occupied": len(concurrent), "events": concurrent}


ACTIONS = {"inspect-storeroom-corridor-load": corridor_load}
