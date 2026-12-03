"""Shared color conventions for analysis graphics and exports."""
import numpy as np

DEFAULTS = {
    "axial":"#EF4444", "shear":"#22C55E", "moment":"#3B82F6", "torsion":"#A855F7",
    "point":"#F97316", "distributed":"#EAB308", "couple":"#06B6D4",
    "reaction":"#64748B", "reaction_moment":"#94A3B8", "deformation":"#D946EF",
    "dead_case":"#475569", "live_case":"#F97316", "wind_case":"#06B6D4",
    "seismic_case":"#EAB308", "temperature_case":"#EC4899", "other_case":"#FFFFFF",
}
LABELS = {
    "axial":"Axial force", "shear":"Shear force", "moment":"Bending moment", "torsion":"Torsional moment",
    "point":"Concentrated force", "distributed":"Distributed load", "couple":"Applied couple",
    "reaction":"Reaction force", "reaction_moment":"Reaction moment", "deformation":"Displacement",
    "dead_case":"Dead load case", "live_case":"Live load case", "wind_case":"Wind load case",
    "seismic_case":"Seismic case", "temperature_case":"Temperature case", "other_case":"Other load case",
}
PALETTE = dict(DEFAULTS)


def color(key):
    return PALETTE[key]


def rgb(key):
    value = color(key)
    return tuple(int(value[i:i+2],16)/255 for i in (1,3,5))


def action(component):
    return ("axial","shear","shear","torsion","moment","moment")[component]


def result_key(kind,component):
    if kind=="member":
        return action(component)
    if kind=="reaction":
        return "reaction_moment" if component is not None and component>=3 else "reaction"
    return "deformation"


def gradient(values,limit,key):
    values = np.asarray(values)
    target = np.asarray(rgb(key))
    neutral = np.full(3,.74)
    amount = np.minimum(abs(values)/limit,1.) if limit else np.zeros_like(values)
    dark = target*.55
    positive = np.where((values<0)[...,None],dark,target)
    colors = neutral + amount[...,None]*(positive-neutral)
    return np.concatenate((colors,np.ones((*values.shape,1))),axis=-1)


def case_key(category):
    return {"DEAD":"dead_case","SDL":"dead_case","LIVE":"live_case","WIND":"wind_case",
            "SEISMIC":"seismic_case","THERMAL":"temperature_case","TEMPERATURE":"temperature_case"}.get(
                str(category).upper(),"other_case")
