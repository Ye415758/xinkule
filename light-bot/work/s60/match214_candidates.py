"""Build isolated Match-214 candidates from the frozen NoBait strategy."""

from pathlib import Path

from hardware_benchmark import BASE
from next_benchmark import replace_once


PATCHES = Path(__file__).with_name("match214_route_policy.py")


def export_candidate(destination, features):
    source = BASE.read_text(encoding="utf-8")
    features = ("bends", *features)
    source = replace_once(source, "frozenset(('bends',))", f"frozenset({features!r})")
    if "mid-gradient" in features:
        source = replace_once(source, "        if remaining <= 70:\n            caution",
                              """        if 200 <= game.turn <= 500 and margin < -60:
            caution = 0.10
            self.experiment_counts["mid_gradient_turn"] += 1
        if remaining <= 70:
            caution""")
    if "danger-zone" in features or "second-expansion" in features:
        source = replace_once(source, "        threats, distances = self._enemy_arrivals",
                              """        self._prepare_route_policy(game, pos, home, enemy_trail)
        threats, distances = self._enemy_arrivals""")
        source = replace_once(source, ") + 0.20\n            if urgent_return",
                              ") + 0.20 + self._route_adjustment(pos, old_plan)\n            if urgent_return")
        source = replace_once(source, "            evaluated.append((value, directions, capture_trail))",
                              """            value += self._route_adjustment(pos, directions)
            evaluated.append((value, directions, capture_trail))""")
        source += "\n\n" + PATCHES.read_text(encoding="utf-8")
    destination.write_text(source, encoding="utf-8")
