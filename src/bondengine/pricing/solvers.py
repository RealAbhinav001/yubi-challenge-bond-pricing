"""Deterministic 1-D root finders.

Both solvers have a hard iteration cap and no randomness, so the same inputs
always produce bit-identical outputs (a requirement for reproducible pricing).
"""

from __future__ import annotations

import math
from typing import Callable, Tuple

from bondengine.errors import ConvergenceError


def brent(
    fn: Callable[[float], float],
    lo: float,
    hi: float,
    *,
    xtol: float = 1e-15,
    ftol: float = 1e-13,
    max_iter: int = 200,
) -> float:
    """Brent-Dekker root finding on a sign-changing bracket ``[lo, hi]``."""
    a, b = lo, hi
    fa, fb = fn(a), fn(b)
    if fa == 0.0:
        return a
    if fb == 0.0:
        return b
    if (fa > 0) == (fb > 0):
        raise ConvergenceError(f"Root is not bracketed: f({a})={fa:.6g}, f({b})={fb:.6g}")
    if abs(fa) < abs(fb):
        a, b, fa, fb = b, a, fb, fa
    c, fc = a, fa
    d = e = b - a
    for _ in range(max_iter):
        if abs(fb) <= ftol:
            return b
        if fa != fc and fb != fc:  # inverse quadratic interpolation
            s = (
                a * fb * fc / ((fa - fb) * (fa - fc))
                + b * fa * fc / ((fb - fa) * (fb - fc))
                + c * fa * fb / ((fc - fa) * (fc - fb))
            )
        else:  # secant
            s = b - fb * (b - a) / (fb - fa)
        tol = 2.0 * 2.220446049250313e-16 * abs(b) + 0.5 * xtol
        mid = (a - b) / 2.0
        use_bisection = (
            not ((3 * a + b) / 4 < s < b or b < s < (3 * a + b) / 4)
            or abs(e) < tol
            or abs(s - b) >= abs(e) / 2
        )
        if use_bisection:
            s = b + mid
            e = d = mid
        else:
            e, d = d, s - b
        c, fc = b, fb
        fs = fn(s)
        # Keep [a, b] a bracket with b the best estimate.
        if (fs > 0) == (fa > 0):
            a, fa = c, fc
        b, fb = s, fs
        if abs(fa) < abs(fb):
            a, b, fa, fb = b, a, fb, fa
        if abs(b - a) <= tol * 2:
            return b
    raise ConvergenceError(f"Brent solver did not converge within {max_iter} iterations")


def safeguarded_newton(
    fn_and_derivative: Callable[[float], Tuple[float, float]],
    x0: float,
    lo: float,
    hi: float,
    *,
    ftol: float = 1e-12,
    xtol: float = 1e-15,
    max_iter: int = 100,
) -> float:
    """Newton's method that falls back to bisection when a step leaves the bracket.

    Assumes ``fn`` is monotonically *decreasing* on ``[lo, hi]`` with a sign
    change (true for price-minus-target as a function of yield).
    """
    x = min(max(x0, lo), hi)
    for _ in range(max_iter):
        f, df = fn_and_derivative(x)
        if abs(f) <= ftol:
            return x
        # Tighten the bracket using monotonicity.
        if f > 0:
            lo = x
        else:
            hi = x
        step_ok = df != 0.0 and math.isfinite(df)
        x_new = x - f / df if step_ok else 0.5 * (lo + hi)
        if not (lo < x_new < hi):
            x_new = 0.5 * (lo + hi)
        if abs(x_new - x) <= xtol * max(1.0, abs(x)):
            return x_new
        x = x_new
    raise ConvergenceError(f"Newton solver did not converge within {max_iter} iterations")
