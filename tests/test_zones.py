import doctest

import pytest

from vericlaim import zones
from vericlaim.zones import ZONES, best_relation, normalize_zone, parse_zones, zone_relation, zones_compatible


@pytest.mark.parametrize(
    "text, expected",
    [
        # French (estimate, image text, sample store)
        ("portiere avant gauche", "front_left_door"),
        ("Portière avant gauche", "front_left_door"),
        ("aile avant gauche", "front_left_fender"),
        ("pare-chocs avant", "front_bumper"),
        ("Pare-chocs arrière", "rear_bumper"),
        ("arriere", "rear"),
        ("Carrosserie arriere", "rear"),
        ("Choc lateral gauche lors d'une manoeuvre de stationnement.", "left_side"),
        ("capot", "hood"),
        ("coffre", "trunk"),
        ("pare-brise", "windshield"),
        ("retroviseur droit", "right_mirror"),
        ("phare avant droit", "front_right_light"),
        ("aile arriere droite", "rear_right_fender"),
        # English (claims)
        ("front left door", "front_left_door"),
        ("left front door", "front_left_door"),
        ("rear right door", "rear_right_door"),
        ("front bumper", "front_bumper"),
        ("Front impact at low speed.", "front"),
        ("left rear quarter panel", "rear_left_fender"),
        ("windscreen", "windshield"),
        ("bonnet", "hood"),
        # already canonical
        ("front_left_door", "front_left_door"),
        # not enough information
        ("Lateral impact while parking.", None),
        ("Engine failure without a collision.", None),
        ("", None),
    ],
)
def test_normalize_zone(text, expected):
    assert normalize_zone(text) == expected


def test_every_normalized_zone_is_canonical():
    for text in ["portiere avant gauche", "aile arriere droite", "feu arriere gauche", "toit", "lunette arriere"]:
        assert normalize_zone(text) in ZONES


def test_parse_estimate_zone_line():
    assert parse_zones("aile avant gauche et portiere avant gauche") == ["front_left_fender", "front_left_door"]
    assert parse_zones("aile et portiere avant gauche") == ["front_left_fender", "front_left_door"]
    assert parse_zones("front bumper, hood") == ["front_bumper", "hood"]
    assert parse_zones("") == []


def test_relations():
    assert zone_relation("front_left_door", "front_left_door") == "same"
    assert zone_relation("front_left_fender", "front_left_door") == "overlap"  # both left side
    assert zone_relation("front_bumper", "front_left_fender") == "overlap"  # both front
    assert zone_relation("front_bumper", "front_left_door") == "disjoint"
    assert zone_relation("rear", "front_left_door") == "disjoint"
    assert zone_relation(None, "rear") == "unknown"
    assert zone_relation("bogus", "rear") == "unknown"


def test_sample_claim_estimate_vs_image_is_consistent():
    estimate = parse_zones("aile avant gauche et portiere avant gauche")
    image = parse_zones("portiere avant gauche")
    assert best_relation(estimate, image) == "same"
    assert zones_compatible(estimate, image)
    # The fender is a front corner, so it touches the front view's area; whether
    # that view shows damage is a severity question for the consistency auditor.
    assert best_relation(estimate, ["front_bumper"]) == "overlap"
    # The rear view is a different area.
    assert not zones_compatible(estimate, ["rear"])
    assert best_relation([], image) == "unknown"


def test_doctests():
    assert doctest.testmod(zones).failed == 0
