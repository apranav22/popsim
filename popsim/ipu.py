"""Multi-level Iterative Proportional Updating (Ye et al. 2009) + integerization.

Shapes: n seed units, K control columns, Z zones (block groups), P parents (tracts).
  A : scipy.sparse CSC (n x K)  incidence (1 per hh/gq category, person counts for person controls)
  T : (Z x K) targets
  W : (n x Z) weights -- every zone of a PUMA is balanced at once, vectorized over Z.

Design note: an earlier two-stage version (tract IPU, then split each unit's tract weight
across block groups) was tested and fit block groups at ~25% TAE vs ~10% for this
single-pass multi-level version, because pinning each unit's BG weights to its tract weight
is far too rigid when ACS block-group cells are noisy/zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import scipy.sparse as sp

from .controls import Control

W_FLOOR = 1e-9  # keeps zero-target categories from permanently locking weights at 0


def build_incidence(units: pd.DataFrame, persons: pd.DataFrame, controls: list[Control]):
    """Returns (A csr n_units x K, column names, {table: n records outside listed categories})."""
    n = len(units)
    blocks, cols, unmapped = [], [], {}
    for c in controls:
        frame = persons if c.unit == "person" else units
        lab = c.recode(frame)
        idx = {cat: j for j, cat in enumerate(c.cats)}
        j = lab.map(idx)
        ok = j.notna().to_numpy()
        unmapped[c.table] = int((lab.notna() & j.isna()).sum())
        rows = frame.unit_idx.to_numpy()[ok] if c.unit == "person" else units.unit_idx.to_numpy()[ok]
        vals = frame[c.count].to_numpy(float)[ok] if c.count else np.ones(ok.sum())
        B = sp.coo_matrix((vals, (rows, j[ok].astype(int).to_numpy())), shape=(n, len(c.cats))).tocsr()
        blocks.append(B)  # coo->csr sums duplicates = person counts per unit
        cols += c.columns()
    return sp.hstack(blocks).tocsr(), cols, unmapped


@dataclass
class FitInfo:
    iterations: int
    converged: bool
    tae: np.ndarray            # per-zone total absolute error / total target
    history: list[float] = field(default_factory=list)
    unsupported: list[int] = field(default_factory=list)  # columns with targets but no seed records


def _tae(A: sp.csc_matrix, W: np.ndarray, T: np.ndarray) -> np.ndarray:
    est = (A.T @ W).T  # Z x K
    return np.abs(est - T).sum(1) / np.maximum(T.sum(1), 1.0)


def _total_tae(A: sp.csc_matrix, W: np.ndarray, T: np.ndarray) -> float:
    """sum |est - target| / sum target over all zones -- the convergence metric (not dominated by tiny zones)."""
    return float(np.abs((A.T @ W).T - T).sum() / max(T.sum(), 1.0))


def _scale_columns(A: sp.csc_matrix, W: np.ndarray, T: np.ndarray, active: np.ndarray):
    for k in active:
        lo, hi = A.indptr[k], A.indptr[k + 1]
        idx, vals = A.indices[lo:hi], A.data[lo:hi]
        cur = vals @ W[idx]                          # (Z,)
        r = np.divide(T[:, k], cur, out=np.ones_like(cur), where=cur > 0)
        W[idx] = np.maximum(W[idx] * r, W_FLOOR)


def _scale_columns_up(A: sp.csc_matrix, W: np.ndarray, T_up: np.ndarray, active: np.ndarray,
                      child_parent: np.ndarray):
    """Parent-level controls: ratio computed on the parent (tract) total, applied to all its children."""
    P = T_up.shape[0]
    for k in active:
        lo, hi = A.indptr[k], A.indptr[k + 1]
        idx, vals = A.indices[lo:hi], A.data[lo:hi]
        cur = np.bincount(child_parent, weights=vals @ W[idx], minlength=P)
        r = np.divide(T_up[:, k], cur, out=np.ones_like(cur), where=cur > 0)
        W[idx] = np.maximum(W[idx] * r[child_parent], W_FLOOR)


def aggregate(W: np.ndarray, child_parent: np.ndarray, n_parents: int) -> np.ndarray:
    """(n x C) child weights -> (n x P) parent weights."""
    G = sp.csr_matrix((np.ones(len(child_parent)), (np.arange(len(child_parent)), child_parent)),
                      shape=(len(child_parent), n_parents))
    return np.asarray(W @ G)


def ipu(A: sp.csc_matrix, T: np.ndarray, W0: np.ndarray, max_iter: int = 300, tol: float = 1e-6, *,
        A_up: sp.csc_matrix | None = None, T_up: np.ndarray | None = None,
        child_parent: np.ndarray | None = None) -> tuple[np.ndarray, FitInfo]:
    """Balance every zone (column of W0) to its row of T.

    Multi-level: A_up / T_up are controls published only for parent zones (e.g. tract-only ACS
    tables); child_parent maps each zone (block group) to its parent row of T_up. Each sweep
    scales zone-level columns per zone, then parent-level columns per parent, so weights live
    at the finest level and parent-only tables are still honoured.
    """
    W = W0.astype(float).copy()
    empty = T.sum(1) == 0
    active = np.flatnonzero(np.diff(A.indptr) > 0)
    unsupported = np.flatnonzero((np.diff(A.indptr) == 0) & (T.sum(0) > 0)).tolist()
    multi = A_up is not None and A_up.shape[1] > 0
    if multi:
        active_up = np.flatnonzero(np.diff(A_up.indptr) > 0)
        P = T_up.shape[0]
    denom = T.sum() + (T_up.sum() if multi else 0.0)

    def total_err():
        e = np.abs((A.T @ W).T - T).sum()
        if multi:
            e += np.abs((A_up.T @ aggregate(W, child_parent, P)).T - T_up).sum()
        return float(e / max(denom, 1.0))

    hist, prev = [], np.inf
    for it in range(1, max_iter + 1):
        # parent-level first: IPU fits the last-applied constraints best, and the zone-level
        # list ends with household + GQ controls, so unit counts per BG are pinned exactly
        if multi:
            _scale_columns_up(A_up, W, T_up, active_up, child_parent)
        _scale_columns(A, W, T, active)
        W[:, empty] = 0.0
        cur = total_err()
        hist.append(cur)
        if abs(prev - cur) < tol:
            break
        prev = cur
    return W, FitInfo(it, it < max_iter, _tae(A, W, T), hist, unsupported)


def integerize(W: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Truncate-replicate-sample (Lovelace & Ballas 2013), per zone. Preserves round(zone total)."""
    out = np.floor(W).astype(np.int64)
    rem = W - out
    for z in range(W.shape[1]):
        m = int(round(W[:, z].sum())) - int(out[:, z].sum())
        p = rem[:, z]
        if m <= 0 or p.sum() <= 0:
            continue
        m = min(m, int((p > 0).sum()))
        pick = rng.choice(len(p), size=m, replace=False, p=p / p.sum())
        out[pick, z] += 1
    return out
