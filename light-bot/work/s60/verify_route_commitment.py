"""Check that only a scored and safe route can replace a cached suffix."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from challenge_candidates import BENDS_CANDIDATES
from matchup_benchmark import export
from verify_matchup import fixture
from arena import load_strategy


def main():
    with TemporaryDirectory() as temp:
        source = Path(temp) / "commit.py"
        export(source, BENDS_CANDIDATES["Python-Bends-Commit"])
        game, bot = fixture(load_strategy(source))
        pos = bot.spawns[0]
        fresh, cached = (1, 2, 3), (1, 0, 3)
        args = SimpleNamespace(turn=150), pos, bot.bases[0], bot.bases[1]
        marked = bot.bits[pos]
        for danger, expected in ((0, fresh[1:]), (marked, cached[1:])):
            bot.safe_replacement = ()
            bot._choose_route(*args, [danger] * 4, [(5, fresh, marked)], 5, fresh)
            bot._remember(pos, fresh, cached)
            assert bot.plan == expected
        assert bot.experiment_counts["safe_suffix_replaced"] == 1
    print("safe suffix replacement and risk veto passed")


if __name__ == "__main__":
    main()
