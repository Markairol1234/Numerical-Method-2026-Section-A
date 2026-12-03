"""DPWH gravity combinations for the modeled highway bridge actions."""

PLAN = "https://www.dpwh.gov.ph/DPWH/sites/default/files/webform/civil_works/advertisement/25a00300_plans.pdf#page=3"
GUIDE = "https://www.dpwh.gov.ph/DPWH/sites/default/files/BSDS%20Design%20Standard%20Guide%20Manual.pdf#page=121"
THERMAL_REFERENCE = "https://www.fhwa.dot.gov/bridge/lrfd/us_ds8.cfm"
WIND_REFERENCE = "https://www.fhwa.dot.gov/bridge/lrfd/us_ds1.cfm"


def extreme_event_gravity(system, include_road_udl=False):
    """Prepare the signed nonseismic part of the published Extreme Event I pattern."""
    from core.dashboard_load_analysis import prepare, restore_loads, serialize_loads

    factors = {"DEAD": 1., "SDL_RAIL": 1., "SDL": 1.}
    if include_road_udl:
        factors["LIVE"] = .5
    for case in factors:
        if case not in system.cases or not system.cases[case].active:
            raise ValueError(f"Extreme Event I requires the active {case} case.")
        if not system.cases[case].self_weight and not any(
            a.case_id == case and a.status in {"applied", "converted"} for a in system.assignments
        ):
            raise ValueError(f"Extreme Event I requires loads in {case}.")
    working = restore_loads(system.model, serialize_loads(system))
    name = "DPWH Extreme Event I gravity component"
    working.combinations = [dict(name=name, factors=factors)]
    return prepare(working, ("combo", name))[0]


def add_bridge_combinations(system):
    """Populate available bridge load patterns without replacing user combinations."""
    available = {load.case_id for load in system.assignments if load.status in {"applied", "converted"}}
    available.update(key for key, case in system.cases.items() if case.self_weight)
    available.intersection_update(key for key, case in system.cases.items() if case.active)
    permanent = ("DEAD", "SDL_RAIL", "SDL")
    existing = {c["name"] for c in system.combinations}

    def add(name, kind, factors, applicability, reference=PLAN,
            source_name="DPWH DGCS Volume 5, Tables 10.3-1 and 10.3-2", **vehicle):
        if name in existing:
            return
        existing.add(name)
        system.combinations.append(dict(
            name=name, type=kind, factors=dict(factors),
            source=f"{source_name}. {reference}",
            verification="Published factors checked. Project load modifier and governing patterns pending.",
            applicability=applicability, **vehicle,
        ))

    for config in system.vehicles:
        if config.get("highway_fatigue") and config.get("active", True):
            name = config["name"]
            add(f"DPWH Fatigue I — {name}", "fatigue", {},
                "One fatigue truck per sweep. The axle forces include 15% impact. "
                "This combination gives factored demand for fatigue assessment of structural details.",
                vehicle=name, vehicle_factor=1.50)

    if not set(permanent) <= available:
        return
    upper = dict(zip(permanent, (1.25, 1.25, 1.50)))
    lower = dict(zip(permanent, (.90, .90, .65)))
    service = dict.fromkeys(permanent, 1.)
    add("DPWH Strength I — permanent upper", "strength", upper,
        "Upper DC and DW factors. Permanent-action effects only. Unit load modifier assumed.", GUIDE)
    add("DPWH Strength I — permanent lower", "strength", lower,
        "Lower DC and DW factors. Permanent-action effects only. Unit load modifier assumed.", GUIDE)
    add("DPWH Service I — permanent", "serviceability", service,
        "Unfactored permanent actions.")

    for key, label in (("LIVE", "eight-lane UDL only"), ("LIVE_FOOTWAY", "footway only"),
                       ("LIVE_CYCLEWAY", "cycleway only")):
        if key in available:
            add(f"DPWH Strength I — {label}", "strength", {**upper, key: 1.75},
                f"Permanent actions and {label}. Unit load modifier assumed.", GUIDE)
            add(f"DPWH Service I — {label}", "serviceability", {**service, key: 1.},
                f"Permanent actions and {label}.")

    for key, sign in (("BR_ROAD_POS_X", "+X"), ("BR_ROAD_NEG_X", "−X")):
        if key in available:
            add(f"DPWH Strength I — road BR {sign}", "strength", {**upper, key: 1.75},
                "Permanent actions and the longitudinal BR response pattern. "
                "Combine with applicable concurrent traffic for design. Unit load modifier assumed.",
                GUIDE, direction=sign)

    for key, label in (("TEMPERATURE", "heating"), ("TEMP_COOLING", "cooling")):
        if key not in system.cases or not system.cases[key].active or not any(
            row["case_id"] == key for row in system.thermal
        ):
            continue
        add(f"Strength I — TU {label} force check", "strength", {**upper, key: .50},
            "Permanent actions with 0.50 TU for force effects using the FHWA AASHTO example. "
            "Other concurrent actions, thermal gradients and bearing restraint require review.", THERMAL_REFERENCE,
            "DPWH DC/DW factors and FHWA steel-girder example Table 8-16 for TU")
        add(f"Service I — TU {label} movement check", "serviceability", {**service, key: 1.20},
            "Permanent actions with 1.20 TU for deformation using the FHWA AASHTO example. "
            "Confirm the effective temperature range and bearing movement basis.", THERMAL_REFERENCE,
            "DPWH DC/DW factors and FHWA steel-girder example Table 8-16 for TU")

    wind_source = "FHWA AASHTO LRFD steel-girder design example Table 1-1"
    for key in sorted(available):
        if not key.startswith("WIND_WS_") and key not in {"WIND", "WIND_NEG_Y"}:
            continue
        sides = {"WIND": "POS", "WIND_NEG_Y": "NEG"}
        label = system.cases[key].name
        wind = {key: 1.40}
        side = sides.get(key)
        if side:
            uplift = f"WIND_UPLIFT_{side}_Y"
            if uplift in available:
                wind[uplift] = 1.40
        for bound, fixed in (("upper permanent", upper), ("lower permanent", lower)):
            add(f"Reference Strength III — {label} · {bound}", "strength", {**fixed, **wind},
                "Wind without traffic. Includes nominal uplift when available for the perpendicular pattern. "
                "Unit load modifier assumed. Verify project wind basis.", WIND_REFERENCE, wind_source)
        traffic_wind = f"WIND_WL_{side}_Y"
        if side and {traffic_wind, "LIVE"} <= available:
            add(f"Reference Strength V — {label} + traffic", "strength",
                {**upper, key: .40, traffic_wind: 1., "LIVE": 1.35},
                "Perpendicular wind on structure and traffic with the nominal eight-lane UDL. "
                "Verify the concurrent vehicle pattern and project wind basis.", WIND_REFERENCE, wind_source)
            add(f"Reference Service I — {label} + traffic", "serviceability",
                {**service, key: .30, traffic_wind: 1., "LIVE": 1.},
                "Perpendicular wind on structure and traffic with the nominal eight-lane UDL. "
                "Verify the concurrent vehicle pattern and project wind basis.", WIND_REFERENCE, wind_source)

    for config in system.vehicles:
        if "lane_loads" not in config or config.get("concurrent_rail") or not config.get("active", True):
            continue
        name = config["name"]
        lane_count = len(config.get("loaded_lanes", (1,)))
        pattern = ("Single-lane moving LL+IM and its own lane UDL." if lane_count == 1
                   else f"{lane_count}-lane synchronized LL+IM and matching lane UDL.")
        add(f"DPWH Strength I — {name}", "strength", upper,
            f"{pattern} Unit load modifier assumed.",
            vehicle=name, vehicle_factor=1.75)
        add(f"DPWH Service I — {name}", "serviceability", service,
            pattern, vehicle=name, vehicle_factor=1.)
