# SPDX-FileCopyrightText: 2025-present Oak Ridge National Laboratory, managed by UT-Battelle
#
# SPDX-License-Identifier: BSD-3-Clause
"""Materialize DB v2 schedule and curve references in refrigeration JSON exports."""

from contextlib import closing
import json
from numbers import Real
from pathlib import Path
import sqlite3


DEFAULT_DATABASE_PATH = (
    Path(__file__).resolve().parents[1] / "database" / "openstudio_refrigeration_system.db"
)
MINUTES_PER_DAY = 24 * 60
DEFROST_FIELDS = ("DefrostScheduleName", "DripDownScheduleName")
CASE_SCHEDULE_FIELDS = (
    "CaseLightingScheduleName",
    "CaseRestockingScheduleName",
    "CaseCreditFractionScheduleName",
)
WALKIN_SCHEDULE_FIELDS = ("LightingScheduleName", "StockingDoorScheduleName")
CASE_CURVE_FIELDS = (
    "LatentCaseCreditCurveName",
    "DefrostEnergyCorrectionCurveName",
)


def _key(name):
    return name.strip().casefold()


def _read_definitions(db_path):
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        schedules = {
            _key(row["name"]): row
            for row in connection.execute("SELECT * FROM refrigeration_schedule_definitions")
        }
        curves = {
            _key(row["name"]): row
            for row in connection.execute("SELECT * FROM refrigeration_case_curves")
        }
    return schedules, curves


def _lookup(catalog, name, kind, load):
    try:
        return catalog[_key(name)]
    except KeyError:
        raise ValueError(
            f"{load['name']!r} references an undefined {kind} {name!r}"
        ) from None


def _day_schedule(name, time_values):
    day_name = f"{name} Default Day"
    return [
        {
            "type": "OS:Schedule:Day",
            "name": day_name,
            "InterpolateToTimestep": "No",
            "TimeValues": [
                {"Hour": end // 60, "Minute": end % 60, "ValueUntilTime": value}
                for end, value in time_values
            ],
        },
        {
            "type": "OS:Schedule:Ruleset",
            "name": name,
            "DefaultDayScheduleName": day_name,
        },
    ]


def _static_schedule(row):
    definition = json.loads(row["definition_json"])
    name, kind = row["name"], row["definition_type"]
    if kind == "constant":
        return [
            {"type": "OS:Schedule:Constant", "name": name, "Value": definition["value"]}
        ]
    if kind == "hourly":
        step = definition["interval_minutes"]
        values = definition["values"]
        if step <= 0 or step * len(values) != MINUTES_PER_DAY:
            raise ValueError(f"Schedule {name!r} must cover an entire day")
        time_values = ((index * step, value) for index, value in enumerate(values, 1))
        return _day_schedule(name, time_values)
    raise ValueError(f"Schedule {name!r} needs component-specific defrost timing")


def _timing_value(load, field, minimum):
    value = load.get(field)
    if (
        isinstance(value, bool)
        or not isinstance(value, Real)
        or not float(value).is_integer()
        or value < minimum
    ):
        raise ValueError(f"{load['name']!r} requires an integer {field} of at least {minimum}")
    return int(value)


def _timed_values(starts, duration):
    """Turn active windows into day-schedule end times, splitting at midnight."""
    intervals = []
    for start in starts:
        end = start + duration
        intervals.append((start, min(end, MINUTES_PER_DAY)))
        if end > MINUTES_PER_DAY:
            intervals.append((0, end - MINUTES_PER_DAY))

    boundaries = {0, MINUTES_PER_DAY}
    for start, end in intervals:
        boundaries.update((start, end))
    ordered = sorted(boundaries)
    return [
        (end, float(any(left <= start < right for left, right in intervals)))
        for start, end in zip(ordered, ordered[1:])
    ]


def _defrost_schedules(load, index):
    duration = _timing_value(load, "DefrostTime", 1)
    dripdown = _timing_value(load, "DripdownTime", 0)
    frequency = _timing_value(load, "DefrostNumber", 1)
    if frequency > 24:
        raise ValueError(f"{load['name']!r} cannot schedule more than 24 defrost cycles per day")
    spacing = (24 // frequency) * 60
    if duration + dripdown > spacing:
        raise ValueError(f"{load['name']!r} defrost and drip-down overlap the next cycle")

    # Use the MCP hourly assignment. Larger selections repeat the 24 start slots.
    starts = [(index * 60 + cycle * spacing) % MINUTES_PER_DAY for cycle in range(frequency)]
    return (
        _day_schedule(f"{load['name']} Defrost Schedule", _timed_values(starts, duration)),
        _day_schedule(
            f"{load['name']} Defrost Drip-Down Schedule",
            _timed_values(starts, duration + dripdown),
        ),
    )


def _case_curve(row):
    if row["form"] != "Cubic":
        raise ValueError(f"Unsupported case curve form for {row['name']!r}: {row['form']!r}")
    return {
        "type": "OS:Curve:Cubic",
        "name": row["name"],
        "Coefficient1Constant": row["coefficient1"],
        "Coefficient2x": row["coefficient2"],
        "Coefficient3x2": row["coefficient3"],
        "Coefficient4x3": row["coefficient4"],
        "MinimumValueofx": row["min_value_x"],
        "MaximumValueofx": row["max_value_x"],
        "InputUnitTypeforX": "Temperature",
        "OutputUnitType": "Dimensionless",
    }


def _add_objects(objects, entries):
    for entry in entries:
        if objects.setdefault(_key(entry["name"]), entry) != entry:
            raise ValueError(f"Conflicting definitions for {entry['name']!r}")


def materialize_load_objects(case_objects, walkin_objects, db_path=DEFAULT_DATABASE_PATH):
    """Return copied loads whose schedule and case-curve references resolve in the export."""
    cases = [dict(load) for load in case_objects]
    walkins = [dict(load) for load in walkin_objects]
    if not cases and not walkins:
        return []

    schedules, curves = _read_definitions(db_path)
    definitions = {}
    defrost_index = 0
    for loads, fields in ((cases, CASE_SCHEDULE_FIELDS), (walkins, WALKIN_SCHEDULE_FIELDS)):
        for load in loads:
            load.setdefault("AvailabilityScheduleName", "Always On")
            if _key(load.get("DefrostType") or "") == "offcycle":
                load.update(dict.fromkeys(DEFROST_FIELDS, "Always Off"))

            timed_types = tuple(
                _lookup(schedules, load[field], "schedule", load)["definition_type"]
                if load.get(field) else None
                for field in DEFROST_FIELDS
            )
            if any(kind and kind.startswith("generated_") for kind in timed_types):
                if timed_types != ("generated_defrost", "generated_dripdown"):
                    raise ValueError(f"{load['name']!r} needs both timed defrost schedule definitions")
                for field, entries in zip(DEFROST_FIELDS, _defrost_schedules(load, defrost_index)):
                    _add_objects(definitions, entries)
                    load[field] = entries[-1]["name"]
                defrost_index += 1
                static_fields = ("AvailabilityScheduleName", *fields)
            else:
                static_fields = ("AvailabilityScheduleName", *fields, *DEFROST_FIELDS)

            for field in static_fields:
                if load.get(field):
                    definition = _lookup(schedules, load[field], "schedule", load)
                    _add_objects(definitions, _static_schedule(definition))
                    load[field] = definition["name"]

    for case in cases:
        for field in CASE_CURVE_FIELDS:
            if case.get(field):
                curve = _lookup(curves, case[field], "curve", case)
                _add_objects(definitions, [_case_curve(curve)])
                case[field] = curve["name"]

    return [*definitions.values(), *cases, *walkins]
