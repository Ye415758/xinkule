"""Keep a newly selected safe continuation when its first move is unchanged."""


class CommitmentStrategy(RouteStrategy):
    def act(self, state):
        self.safe_replacement = ()
        return super().act(state)

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        value, plan = super()._choose_route(game, pos, home, enemy_home, threats, evaluated, value, plan)
        # The main planner compares the old route with a continuity bonus.
        # Only replace it with a fully scored route that passed the threat check.
        if len(plan) > 1 and any(route == plan and not marks & threats[len(route)]
                                 for _, route, marks in evaluated):
            self.safe_replacement = plan
        return value, plan

    def _remember(self, pos, plan, old_plan=()):
        if (plan == self.safe_replacement and plan[:1] == old_plan[:1]
                and plan != old_plan):
            self.experiment_counts["safe_suffix_replaced"] += 1
            old_plan = ()
        super()._remember(pos, plan, old_plan)
