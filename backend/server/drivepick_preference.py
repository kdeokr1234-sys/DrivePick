"""Rank and learn from two DrivePick routes using green score and distance.

Pass each route as returned by the routing engine, with `distance_km` and
`scores.green`. Put the shortest route first when comparing it with a scenic
route. The profile needs `green_weight` and `distance_weight`; optional
`green_unit` and `learning_rate` default to the prototype values 0.1 and 0.10.

The caller loads the user's weights and saves the result of `update_weights`
once per confirmed comparison. Both functions keep their inputs unchanged.
"""

from math import isfinite, tanh


def _compare(route_a, route_b, weights):
    green_unit = weights.get("green_unit", 0.1)
    if not isfinite(green_unit) or green_unit <= 0:
        raise ValueError("green_unit must be finite and positive")

    green_delta = (route_a["scores"]["green"] - route_b["scores"]["green"]) / green_unit
    distance_delta = route_b["distance_km"] - route_a["distance_km"]
    score = weights["green_weight"] * green_delta + weights["distance_weight"] * distance_delta
    if not isfinite(score):
        raise ValueError("Route scores, distances and weights must produce a finite comparison")

    return green_delta, distance_delta, score


def recommend_route(route_a, route_b, weights):
    """Return 'A' or 'B'. A wins a tie."""
    _, _, score = _compare(route_a, route_b, weights)
    return "A" if score >= -1e-12 else "B"


def update_weights(route_a, route_b, choice, weights):
    """Return the two updated weights after an explicit 'A' or 'B' choice."""
    if choice not in ("A", "B"):
        raise ValueError("choice must be 'A' or 'B'")

    learning_rate = weights.get("learning_rate", 0.10)
    if not isfinite(learning_rate) or learning_rate <= 0:
        raise ValueError("learning_rate must be finite and positive")

    green_delta, distance_delta, score = _compare(route_a, route_b, weights)
    probability_a = 0.5 * (1 + tanh(score / 2))
    target = {"A": 1, "B": 0}[choice]
    step = learning_rate * (target - probability_a)

    return {
        "green_weight": weights["green_weight"] + step * green_delta,
        "distance_weight": weights["distance_weight"] + step * distance_delta,
    }
