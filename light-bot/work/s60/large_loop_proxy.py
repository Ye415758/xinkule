"""Large-loop sparring policy inspired by the Match-214 summary."""


class LargeLoopProxy(Strategy):
    def __init__(self, init):
        super().__init__(init)
        self.experiment_counts = Counter()

    def _large_runs(self, pos, direction, home, trail, limit):
        # Make room for long straight legs before the search deadline.
        runs = list(self._runs(pos, direction, home, trail, limit))
        return sorted(runs, key=lambda run: (abs(run[0] - 15), -run[0]))

    @staticmethod
    def _efficiency(turns, risk, caution):
        # Bias the existing shortlist toward large closures around 34 turns.
        duration = 1 + abs(turns - 34) / 100
        return 1 / (duration * (1 + (0.14 if caution >= 0.4 else 0.08) * risk))

    def _route_value(self, trail, turns, home, enemy_home, current, threats, caution, remaining):
        # Use the reference planner's exact territory score for shortlisted routes.
        score = super()._route_value(
            trail, turns, home, enemy_home, current, threats, caution, remaining
        )
        if score >= 150 and not trail & threats[turns]:
            score += 20
        return score / 15


Strategy = LargeLoopProxy
