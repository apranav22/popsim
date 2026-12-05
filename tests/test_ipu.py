import numpy as np
import scipy.sparse as sp

from popsim.ipu import aggregate, integerize, ipu


def _toy(seed=0, n=400, zones=3):
    """Random hh + person incidence; targets generated from known weights so they are consistent."""
    rng = np.random.default_rng(seed)
    hh_type = rng.integers(0, 3, n)
    A_hh = sp.csr_matrix((np.ones(n), (np.arange(n), hh_type)), shape=(n, 3))
    A_p = sp.csr_matrix(rng.poisson(1.0, (n, 4)).astype(float))
    A = sp.hstack([A_hh, A_p]).tocsc()
    W_true = rng.gamma(2.0, 10.0, (n, zones))
    T = (A.T @ W_true).T
    return A, T, W_true


def test_ipu_matches_consistent_targets():
    A, T, _ = _toy()
    W0 = np.ones((A.shape[0], T.shape[0])) * 5
    W, info = ipu(A, T, W0, max_iter=2000, tol=1e-12)
    est = (A.T @ W).T
    assert np.allclose(est, T, rtol=1e-3), np.abs(est / T - 1).max()
    assert info.tae.max() < 1e-3


def test_multilevel_matches_child_and_parent_controls():
    A, T, W_true = _toy(zones=4)
    child_parent = np.array([0, 0, 1, 1])
    # first 5 columns published per child zone, last 2 only per parent
    A_c, A_p = A[:, :5].tocsc(), A[:, 5:].tocsc()
    T_c = T[:, :5]
    T_p = (A_p.T @ aggregate(W_true, child_parent, 2)).T
    W, info = ipu(A_c, T_c, np.ones_like(W_true) * 5, max_iter=3000, tol=1e-12,
                  A_up=A_p, T_up=T_p, child_parent=child_parent)
    assert np.allclose((A_c.T @ W).T, T_c, rtol=1e-3)
    assert np.allclose((A_p.T @ aggregate(W, child_parent, 2)).T, T_p, rtol=1e-3)


def test_empty_zone_stays_empty():
    A, T, _ = _toy(zones=3)
    T[1] = 0
    W, _ = ipu(A, T, np.ones((A.shape[0], 3)), max_iter=200)
    assert (W[:, 1] == 0).all()


def test_integerize_preserves_zone_totals():
    rng = np.random.default_rng(1)
    W = rng.gamma(0.5, 2.0, (500, 6))
    C = integerize(W, rng)
    assert (C >= np.floor(W)).all() and (C <= np.floor(W) + 1).all()
    assert np.array_equal(C.sum(0), np.round(W.sum(0)).astype(int))
