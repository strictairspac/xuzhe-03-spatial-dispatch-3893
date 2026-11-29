from src.encoding import canonical


def make_export(profile: dict, run: dict) -> str:
    return canonical({
        "project": profile["project"], "direction": profile["direction"],
        "run_id": run["id"], "input_id": run["input_id"], "checksum": run["checksum"],
        "closure_version": {
            "id": run["closure_version_id"],
            "revision": run["closure_revision"],
            "checksum": run["closure_checksum"],
            "closures": run["closures"],
        },
        "stale": run["stale"],
        "superseded_by": run["superseded_by"],
        "evidence": run["evidence"],
    })
