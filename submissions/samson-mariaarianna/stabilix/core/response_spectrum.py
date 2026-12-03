"""Directional elastic response from mass-normalized bridge modes."""
from dataclasses import dataclass

import numpy as np

from analysis.frame3d_adapter import solve_modal, solve_static
from core.load_system import GRAVITY


@dataclass(frozen=True)
class SpectrumResponse:
    periods: np.ndarray
    acceleration_g: np.ndarray
    modal_mass: np.ndarray
    directional_mass: np.ndarray
    base_reactions: np.ndarray
    nodes: list
    translations: np.ndarray
    member_ids: list
    end_actions: np.ndarray
    extreme_event: "ExtremeEventResponse | None" = None


@dataclass(frozen=True)
class ExtremeEventResponse:
    base_reactions: np.ndarray
    translations: np.ndarray
    end_actions: np.ndarray


def orthogonal_bounds(gravity, directional):
    """Return signed lower and upper component bounds and the governing primary axis."""
    x, y = np.moveaxis(directional, -1, 0)
    x_primary, y_primary = x + .30*y, .30*x + y
    peak = np.maximum(x_primary, y_primary)
    return np.stack((gravity - peak, gravity + peak, x_primary >= y_primary), axis=-1)


def cqc_correlation(frequencies, damping=.05):
    ratios = frequencies[:, None] / frequencies
    return (8 * damping**2 * (1 + ratios) * ratios**1.5 /
            ((1 - ratios**2)**2 + 4 * damping**2 * ratios * (1 + ratios)**2))


def solve_response_spectrum(model, spectrum, n_modes, lumped_masses, gravity_snapshot=None):
    modal = solve_modal(model, n_modes, lumped_masses=lumped_masses)
    if not np.all(np.isfinite(modal.freqs)) or np.any(modal.freqs <= 0):
        raise ValueError("Response-spectrum analysis requires a stable model with positive modal frequencies.")
    periods = 1 / modal.freqs
    accelerations = np.array([spectrum.acceleration(t) for t in periods])
    amplitudes = modal.modal_participation * (
        GRAVITY * accelerations / (2 * np.pi * modal.freqs)**2)[:, None]
    correlation = cqc_correlation(modal.freqs)

    def combine(shapes):
        peaks = shapes[..., :, None] * amplitudes
        squared = np.einsum("...id,ij,...jd->...d", peaks, correlation, peaks, optimize=True)
        return np.sqrt(np.maximum(squared, 0.))

    translations = combine(modal.mode_shapes).reshape(-1, 6, 2)[:, :3, :]
    member_modes = np.array([m["k_cond"] @ m["T"] @ modal.mode_shapes[m["dofs"]]
                             for m in modal.members])
    base_reactions = combine(modal.modal_base_actions)
    end_actions = combine(member_modes)
    member_ids = [m["id"] for m in modal.members]
    extreme = None
    if gravity_snapshot is not None:
        gravity = solve_static(gravity_snapshot)
        if not gravity.ok or not gravity.equilibrium_ok:
            raise ValueError(f"Extreme Event I gravity equilibrium failed. {gravity.message}")
        extreme = ExtremeEventResponse(
            orthogonal_bounds(gravity.reactions.reshape(-1, 6)[:, :3].sum(axis=0), base_reactions),
            orthogonal_bounds(np.array([gravity.U[6 * gravity.index[n]:6 * gravity.index[n] + 3]
                                        for n in modal.node_ids]), translations),
            orthogonal_bounds(np.array([gravity.end_forces[mid] for mid in member_ids]), end_actions),
        )
    return SpectrumResponse(
        periods, accelerations, modal.modal_participation**2, modal.directional_mass,
        base_reactions, modal.node_ids, translations, member_ids, end_actions, extreme,
    )
