# Threat analyzer (S60 R2)

`s60_threat.hpp` adds a deterministic short-horizon threat map and a conservative simultaneous-action tactical search.

## Semantics

- Reachability is indexed by movement substep, not only by turn. The precomputed `Board::move` preserves the rule that speed is selected from the turn's starting cell.
- The reach map is a kinematic superset: it respects board edges, obstacles, heading constraints, wind, and currently-known own trails. It does not claim every marked cell remains reachable after the opponent changes trails or captures land.
- Attack authorization does not use the kinematic superset. It requires a completed joint-action search using the exact `step()` transition, including collisions, trail cuts, closure, scoring, repair, and respawn.
- The search uses conservative pure max-min ordering for simultaneous actions. This is a lower-bound policy, not a general solution of the simultaneous matrix game's mixed-strategy equilibrium.
- If the time or node budget is exhausted, `complete` is false and no attack is authorized.

## Integration

The R2 planner invokes a three-turn tactical search only when beams are within Manhattan distance 16. It has a 14 ms deadline and 1,200-node budget. The normal route planner remains the fallback. A forced attack is accepted only when the worst reply leaves our beam alive and the opponent has suffered at least one down event during the horizon.

## Focused test

From `light-bot/work/s60`:

`g++ -std=c++17 -O2 -Wall -Wextra -Wpedantic -I../../output/s60_r2 verify_threat.cpp -o verify-threat`

`./verify-threat`

This checks ordinary movement, second-substep wind reach, self-trail stopping, and fail-closed behavior under an exhausted node budget. It does not replace Python-reference differential tests or the full league evaluation.
