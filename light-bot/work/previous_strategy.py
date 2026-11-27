"""光点赛题测试 Bot，替换 Python 模板中的 strategy.py。"""

from sdk import InitState, TurnState


LEFT = {"U": "L", "L": "D", "D": "R", "R": "U"}
RIGHT = {left: direction for direction, left in LEFT.items()}
SIDE_LENGTH = 4


class Strategy:
    def __init__(self, init: InitState):
        self.seat = init.seat
        self.previous = None
        self.straight_steps = 0

    def act(self, state: TurnState) -> str:
        me = state.me
        if not me.alive:
            self.previous = None
            self.straight_steps = 0
            return me.dir

        game = state.game
        seat = self.seat
        enemy_seat = 1 - seat
        enemy = game.beams[enemy_seat]
        turns = (LEFT[me.dir], RIGHT[me.dir])

        x, y, heading = me.x, me.y, me.dir
        if game.owner[game.idx(x, y)] == seat or self.previous is None:
            self.straight_steps = 0
        else:
            old_x, old_y, old_heading = self.previous
            distance = abs(x - old_x) + abs(y - old_y)
            if heading == old_heading:
                self.straight_steps += distance
            else:
                self.straight_steps = distance
        self.previous = (x, y, heading)

        # 直行四格后尝试左转，用短边绕回领地。
        if self.straight_steps >= SIDE_LENGTH:
            choices = (turns[0], heading, turns[1])
        else:
            choices = (heading, *turns)

        if enemy.alive:
            replies = (enemy.dir, LEFT[enemy.dir], RIGHT[enemy.dir])
        else:
            replies = (None,)
        current_margin = state.score[seat] - state.score[enemy_seat]

        best_direction = choices[0]
        best_rank = None
        for direction in choices:
            survives = 0
            opponent_down = 0
            margin_changes = []
            for reply in replies:
                commands = [None, None]
                commands[seat] = direction
                commands[enemy_seat] = reply
                sim = game.copy()
                events = sim.step(commands)

                survives += int(sim.beams[seat].alive)
                opponent_down += int(enemy.alive and not sim.beams[enemy_seat].alive)
                # 只有闭合会改变领地，得分由引擎计算。
                margin_change = 0
                if any(event["t"] == "close" for event in events):
                    margin_change = sim.score(seat) - sim.score(enemy_seat) - current_margin
                margin_changes.append(margin_change)

            # 先比能存活的应对数，再比最差分差变化和令对手坠落的应对数。
            rank = (survives, min(margin_changes), opponent_down)
            if best_rank is None or rank > best_rank:
                best_direction, best_rank = direction, rank

        return best_direction
