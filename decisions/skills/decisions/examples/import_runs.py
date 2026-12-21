"""Small SQLite experiment for the coding decision in coding.html."""

import inspect
import json
import sqlite3
from pathlib import Path
from xml.etree import ElementTree as ET


class InvalidGPX(ValueError):
    pass


def save_run(db, file):
    name, data = file
    # Deliberately write before parsing, to test that even this row rolls back.
    db.execute("INSERT INTO runs (name) VALUES (?)", (name,))
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise InvalidGPX(name, "Invalid XML") from exc
    points = root.findall("./{*}trk/{*}trkseg/{*}trkpt")
    if len(points) < 2:
        raise InvalidGPX(name, "Missing track")
    db.execute("UPDATE runs SET points = ? WHERE name = ?", (len(points), name))


def per_file(db, files):
    errors = []
    for file in files:
        try:
            with db:
                save_run(db, file)
        except InvalidGPX as err:
            errors.append(err)
    return errors


def whole_batch(db, files):
    errors = []
    try:
        with db:
            for file in files:
                save_run(db, file)
    except InvalidGPX as err:
        errors.append(err)
    return errors


def run_trial(fn, files):
    db = sqlite3.connect(":memory:", isolation_level="DEFERRED")
    try:
        db.execute("CREATE TABLE runs(name TEXT PRIMARY KEY, points INTEGER)")
        db.execute("INSERT INTO runs VALUES ('existing.gpx', 2)")
        db.commit()
        attempts = []
        db.set_trace_callback(
            lambda sql: attempts.append(sql) if sql.startswith("INSERT") else None
        )
        errors = dict(err.args for err in fn(db, files))
        expected = len(files)
        if errors and fn == whole_batch:
            expected = 1 + [name for name, _ in files].index(next(iter(errors)))
        assert len(attempts) == expected
        rows = dict(db.execute("SELECT name, points FROM runs"))
        assert rows.pop("existing.gpx") == 2
        assert all(count == 2 for count in rows.values())
        assert not db.in_transaction
        return rows, errors
    finally:
        db.close()


def experiment():
    good = (
        '<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1" creator="test">'
        '<trk><trkseg><trkpt lat="59.33" lon="18.05"/>'
        '<trkpt lat="59.34" lon="18.06"/></trkseg></trk></gpx>'
    )
    files = [
        ("morning.gpx", good),
        ("lunch.gpx", good.replace("18.05", "18.02")),
        ("evening.gpx", good.replace("18.05", "18.09")),
    ]
    names = [name for name, _ in files]
    damaged = [files[0], ("lunch.gpx", good[:90]), files[2]]
    results = {}
    for fn in (per_file, whole_batch):
        # The naive happy-path and single-file tests cannot distinguish the policies.
        assert run_trial(fn, []) == ({}, {})
        assert run_trial(fn, files) == (dict.fromkeys(names, 2), {})
        assert run_trial(fn, damaged[1:2]) == ({}, {"lunch.gpx": "Invalid XML"})
        for pos in range(3):
            mixed = files.copy()
            mixed[pos] = names[pos], good[:90]
            rows, errors = run_trial(fn, mixed)
            assert errors == {names[pos]: "Invalid XML"}
            assert set(rows) == (set(names) - {names[pos]} if fn == per_file else set())
        rows, errors = run_trial(fn, damaged)
        result = ["Saved" if name in rows else errors.get(name) for name in names]
        assert result == (
            ["Saved", "Invalid XML", "Saved"] if fn == per_file else [None, "Invalid XML", None]
        )
        if fn == whole_batch:
            result = ["Rolled back", result[1], "Not attempted"]
        results[fn.__name__] = {"code": inspect.getsource(fn).rstrip(), "states": result}
    return {"files": names, "variants": results}


if __name__ == "__main__":
    data = experiment()
    html = Path(__file__).with_name("coding.html")
    embedded = (
        html.read_text(encoding="utf-8")
        .split('<script type="application/json" id="trial">')[1]
        .split("</script>")[0]
    )
    assert json.loads(embedded) == data, (
        "Displayed results or source differ from the SQLite experiment"
    )
    print("SQLite results match the example.")
