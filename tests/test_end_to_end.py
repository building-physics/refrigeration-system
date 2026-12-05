import json

import pytest

from refrigeration.building_unit import SuperMarketSystem
from refrigeration.case_walkin_objects import (
    prepare_and_store_case_and_walkin_objects,
)
from refrigeration.compressor import (
    prepare_and_store_compressor_objects,
    summarize_compressor_assignment,
)
from refrigeration.condenser import prepare_and_store_condenser_objects
from refrigeration.full_export import export_full_refrigeration_system_to_json
from refrigeration.rack_assignment import assign_racks_to_cases_and_walkins
from refrigeration.system_objects import (
    prepare_and_store_system_and_casewalkin_lists,
)
from refrigeration.utils import set_mode


def _build_complete_model(db_path, template, output_path):
    selected = SuperMarketSystem(template, db_path)
    selected.load_defaults()

    mt_racks, lt_racks, case_data, walkin_data = (
        assign_racks_to_cases_and_walkins(
            db_path, selected.cases, selected.walkins
        )
    )
    case_walkin = prepare_and_store_case_and_walkin_objects(
        case_data, walkin_data, selected.cases, selected.walkins,
        "MainSales", "ActiveStorage",
    )
    mt_info, lt_info = summarize_compressor_assignment(
        mt_racks, lt_racks, template, db_path
    )
    compressor = prepare_and_store_compressor_objects(
        mt_info, lt_info, template, db_path
    )
    condenser = prepare_and_store_condenser_objects(
        mt_info, lt_info, template, db_path
    )
    systems = prepare_and_store_system_and_casewalkin_lists(
        selected.cases, selected.walkins, mt_racks, lt_racks, template
    )

    set_mode("automated")
    export_full_refrigeration_system_to_json(
        mt_compressors=compressor["mt_compressors"],
        lt_compressors=compressor["lt_compressors"],
        mt_power_curve=compressor["mt_power_curve"],
        mt_capacity_curve=compressor["mt_capacity_curve"],
        lt_power_curve=compressor["lt_power_curve"],
        lt_capacity_curve=compressor["lt_capacity_curve"],
        mt_condensers=condenser["mt_condensers"],
        lt_condensers=condenser["lt_condensers"],
        mt_curves=condenser["mt_curves"],
        lt_curves=condenser["lt_curves"],
        case_objects=case_walkin["case_objects"],
        walkin_objects=case_walkin["walkin_objects"],
        system_and_casewalkin_objects=systems,
        case_zone_name="MainSales",
        walkin_zone_name="ActiveStorage",
        output_path=str(output_path),
        db_path=db_path,
    )
    return json.loads(output_path.read_text(encoding="utf-8"))


def _assert_reference_exists(owner, field, names):
    reference = owner.get(field)
    assert reference, f"Missing {field} in {owner.get('name')}"
    assert reference in names, (
        f"{owner.get('name')} references missing {field}: {reference}"
    )


def test_complete_automated_model_has_valid_object_graph(
    db_path, template, tmp_path
):
    document = _build_complete_model(
        db_path, template, tmp_path / f"{template}_full.json"
    )
    objects = document["objects"]
    names = {obj["name"] for obj in objects if obj.get("name")}
    named_objects = [obj for obj in objects if obj.get("name")]
    by_name = {obj["name"]: obj for obj in named_objects}

    assert document["Building"] == "SuperMarket"
    assert len(names) == len(named_objects), "Duplicate object names found"
    assert by_name["Always On"]["Value"] == 1.0
    assert by_name["Always Off"]["Value"] == 0.0
    assert by_name["Case Credit Schedule"]["Value"] == 1.0
    assert by_name["Coffin Defrost Curve"]["Coefficient1Constant"] == 0.3475
    assert by_name["Coffin Defrost Curve"]["MinimumValueofx"] == -55.0

    for obj in objects:
        if obj.get("type") == "OS:Refrigeration:Compressor":
            _assert_reference_exists(
                obj, "RefrigerationCompressorPowerCurveName", names
            )
            _assert_reference_exists(
                obj, "RefrigerationCompressorCapacityCurveName", names
            )
        elif obj.get("type") == "OS:Refrigeration:Condenser:AirCooled":
            _assert_reference_exists(obj, "RatedEffectiveTotalHeatRejectionRateCurveName", names)
        elif obj.get("type") == "OS:Refrigeration:System":
            assert obj["MinimumCondensingTemperature"] == 25.0
            _assert_reference_exists(obj, "CondenserName", names)
            _assert_reference_exists(obj, "CaseAndWalkInListName", names)
        elif obj.get("type") == "OS:Schedule:Ruleset":
            _assert_reference_exists(obj, "DefaultDayScheduleName", names)
            assert by_name[obj["DefaultDayScheduleName"]]["type"] == "OS:Schedule:Day"
        elif obj.get("type") == "OS:Schedule:Day":
            final = obj["TimeValues"][-1]
            assert (final["Hour"], final["Minute"]) == (24, 0)
        elif obj.get("type") == "OS:Refrigeration:Case":
            for field in (
                "AvailabilityScheduleName", "CaseLightingScheduleName",
                "DefrostScheduleName", "DripDownScheduleName",
                "CaseRestockingScheduleName", "CaseCreditFractionScheduleName",
                "LatentCaseCreditCurveName",
            ):
                _assert_reference_exists(obj, field, names)
            if obj["DefrostEnergyCorrectionCurveName"]:
                _assert_reference_exists(obj, "DefrostEnergyCorrectionCurveName", names)
            if obj["DefrostType"].lower() == "offcycle":
                assert obj["DefrostScheduleName"] == obj["DripDownScheduleName"] == "Always Off"
            else:
                assert obj["DripdownTime"] == 15.0
        elif obj.get("type") == "OS:Refrigeration:WalkIn":
            for field in (
                "AvailabilityScheduleName", "LightingScheduleName",
                "DefrostScheduleName", "DripDownScheduleName", "StockingDoorScheduleName",
            ):
                _assert_reference_exists(obj, field, names)
            if obj["DefrostType"].lower() == "offcycle":
                assert obj["DefrostScheduleName"] == obj["DripDownScheduleName"] == "Always Off"
            else:
                assert obj["DripdownTime"] == 15.0
        elif obj.get("type") == "OS:Refrigeration:CaseAndWalkInList":
            for reference in obj.get("CaseAndWalkInNames", []):
                assert reference in names, (
                    f"{obj['name']} references missing case/walk-in: {reference}"
                )

    assert sum(obj.get("type") == "OS:Refrigeration:Case" for obj in objects) == 14
    assert sum(obj.get("type") == "OS:Refrigeration:WalkIn" for obj in objects) == 10



def test_case_walkin_export_keeps_defrost_dripdown_active_through_midnight(
    db_path, tmp_path
):
    from refrigeration.json_io import export_cases_and_walkins_to_json

    template = "old"
    store = SuperMarketSystem(template, db_path)
    store.load_defaults()
    _, _, _, walkin_data = assign_racks_to_cases_and_walkins(db_path, [], store.walkins)
    objects = prepare_and_store_case_and_walkin_objects(
        {}, walkin_data, [], store.walkins, "MainSales", "ActiveStorage"
    )["walkin_objects"]
    freezer = next(obj for obj in objects if obj["DefrostType"] == "Electric")
    cooler = next(obj for obj in objects if obj["DefrostType"].lower() == "offcycle")
    selected = [cooler, *[dict(freezer, name=f"Freezer {index}") for index in range(25)]]
    original_ref = selected[-2]["DripDownScheduleName"]

    output_path = tmp_path / "cases_and_walkins.json"
    export_cases_and_walkins_to_json([], selected, output_path=output_path, db_path=db_path)
    exported = json.loads(output_path.read_text(encoding="utf-8"))["objects"]
    by_name = {obj["name"]: obj for obj in exported}

    def values(load_name, field):
        ruleset = by_name[by_name[load_name][field]]
        return [
            (item["Hour"] * 60 + item["Minute"], item["ValueUntilTime"])
            for item in by_name[ruleset["DefaultDayScheduleName"]]["TimeValues"]
        ]

    assert values("Freezer 23", "DefrostScheduleName") == [
        (660, 0.0), (705, 1.0), (1380, 0.0), (1425, 1.0), (1440, 0.0),
    ]
    # Use 60 minutes of defrost plus 15 additional minutes to force a midnight wrap.
    selected[-2]["DefrostTime"] = 60
    export_cases_and_walkins_to_json([], selected, output_path=output_path, db_path=db_path)
    exported = json.loads(output_path.read_text(encoding="utf-8"))["objects"]
    by_name = {obj["name"]: obj for obj in exported}
    assert values("Freezer 23", "DripDownScheduleName") == [
        (15, 1.0), (660, 0.0), (735, 1.0), (1380, 0.0), (1440, 1.0),
    ]
    assert values("Freezer 0", "DefrostScheduleName") == values(
        "Freezer 24", "DefrostScheduleName"
    )
    assert selected[-2]["DripDownScheduleName"] == original_ref
