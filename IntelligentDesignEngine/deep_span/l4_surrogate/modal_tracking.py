"""Training-only modal branch tracking from signed platform coordinates."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from .schema import ModalStateObservation, require


def _unit(shapes: np.ndarray) -> np.ndarray:
    length = np.linalg.norm(shapes, axis=-1, keepdims=True)
    return np.divide(shapes, length, out=np.zeros_like(shapes, dtype=float), where=length > 0)


def modal_assurance_criterion(reference: np.ndarray, candidate: np.ndarray) -> np.ndarray:
    """Pairwise MAC for real mode-by-coordinate matrices, invariant to sign and scale."""
    a, b = np.asarray(reference, dtype=float), np.asarray(candidate, dtype=float)
    require(a.ndim == b.ndim == 2 and a.shape[1] == b.shape[1]
            and np.isfinite(a).all() and np.isfinite(b).all(), "incompatible MAC coordinates")
    return np.clip((_unit(a) @ _unit(b).T) ** 2, 0., 1.)


def _features(obs: ModalStateObservation, n: int) -> tuple[np.ndarray, np.ndarray]:
    require(len(obs.hz) >= n, "insufficient observed modes")
    hz, z, y = obs.transfer_coordinates()
    # Remove common frequency scaling between bridges. Never discard relative
    # signs between axes or landings when computing the mode directions.
    log_f = np.log(hz[:n])
    return log_f - log_f.mean(), np.vstack((z, y))[:, :n].T


@dataclass(frozen=True)
class ModalBranchTracker:
    """Frozen reference for a fold. Its assignment maps branch -> measured mode."""

    log_frequency: np.ndarray
    shapes: np.ndarray

    def _match(self, frequency: np.ndarray, shapes: np.ndarray) -> np.ndarray:
        mac = modal_assurance_criterion(self.shapes, shapes)
        gap = self.log_frequency[:, None] - frequency
        # Parallel branches often have indistinguishable MAC. Resolve them by
        # frequency continuity and relative participation, without greedy reuse.
        a = np.linalg.norm(self.shapes, axis=1)[:, None]
        b = np.linalg.norm(shapes, axis=1)
        amplitude_gap = abs(a-b) / np.maximum(a+b, 1e-12)
        # A single strongly participating direction is easily stolen by a
        # nearly invisible higher mode with the same MAC. For such directions
        # weight MAC by participation overlap. In crowded families, amplitude
        # can migrate between neighbours, so keep the frequency tie-breaker.
        peers = modal_assurance_criterion(self.shapes, self.shapes)
        crowded = ((peers > 0.7) & (a.T > np.median(a))).sum(axis=1)[:, None] > 1
        overlap = 2*a*b / np.maximum(a*a + b*b, 1e-12)
        cost = np.where(crowded, 1. - mac + 1.5 * gap**2 + 0.45 * amplitude_gap,
                        1. - mac * overlap + 2. * gap**2 + 0.8 * (1. - overlap))
        return linear_sum_assignment(cost)[1]

    @classmethod
    def fit(cls, observations: Sequence[ModalStateObservation], n_modes: int) -> ModalBranchTracker:
        """Align the training fold to a representative spectrum, then refine its axes."""
        require(bool(observations), "empty MAC training set")
        rows = [_features(o, n_modes) for o in observations]
        frequencies = np.stack([f for f, _ in rows])
        shapes = np.stack([v for _, v in rows])
        median = np.median(frequencies, axis=0)
        anchor = int(np.argmin(np.sum((frequencies - median)**2, axis=1)))
        ref = cls(frequencies[anchor], shapes[anchor])
        for _ in range(2):
            order = np.stack([ref._match(f, v) for f, v in rows])
            indices = np.arange(len(rows))[:, None], order
            matched = shapes[indices]
            # Averaging signed vectors directly can annihilate a branch. The
            # dominant eigenvector of the mean projector is sign-independent.
            v = _unit(matched)
            projectors = np.einsum("nki,nkj->kij", v, v)
            direction = np.linalg.eigh(projectors)[1][:, :, -1]
            magnitude = np.median(np.linalg.norm(matched, axis=-1), axis=0)
            ref = cls(np.median(frequencies[indices], axis=0), direction * magnitude[:, None])
        return ref

    def permutation(self, observation: ModalStateObservation) -> tuple[int, ...]:
        """Pair an already measured training row, never a prediction query."""
        return tuple(self._match(*_features(observation, len(self.log_frequency))).tolist())

    def align(self, observation: ModalStateObservation) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Permute frequencies and both signed axes together, preserving the exact FRF."""
        order = self.permutation(observation)
        return tuple(np.take(a, order, axis=-1) for a in observation.transfer_coordinates())
