"""Priority tests for trailers.targets. Run: python3 -m unittest test_trailers"""
import json
import os
import tempfile
import unittest
from pathlib import Path

import trailers


def week_payload(films, tv, india_films, india_tv, world):
    def chart(points, india):
        return {"points": points,
                "ranks": {"IN": india,
                          "AE": list(range(len(points)))}}
    return {"week": "2026-12-20", "world": world,
            "charts": {"Films": chart(films, india_films),
                       "TV": chart(tv, india_tv)}}


class TargetsPriorityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cwd = os.getcwd()
        root = Path(self.tmp.name)
        (root / "weeks").mkdir()
        latest = week_payload(
            films=[["India Film One", 100, 5, 1], ["Abroad Film", 90, 9, 2],
                   ["India Film Two", 80, 3, 0], ["World Film EN", 10, 1, 0]],
            tv=[["India Show One", 100, 4, 1], ["Abroad Show", 90, 8, 1],
                ["India Show Two", 80, 2, 0]],
            india_films=[0, 2], india_tv=[0, 2],
            world={"Films (English)": [["World Film EN", 1, 1, 1]],
                   "Films (Non-English)": [["World Film NE", 1, 1, 1]],
                   "TV (English)": [["World Show EN", 1, 1, 1]],
                   "TV (Non-English)": [["World Show NE", 1, 1, 1]]},
        )
        older = week_payload(
            films=[["Old India Film", 50, 2, 0], ["Older Only", 40, 1, 0],
                   ["Abroad Film", 60, 3, 1]],
            tv=[["Old India Show", 50, 2, 0], ["Abroad Show", 60, 3, 0]],
            india_films=[0, 2], india_tv=[0, 1],
            world={"Films (English)": [], "Films (Non-English)": [],
                   "TV (English)": [], "TV (Non-English)": []},
        )
        (root / "weeks" / "2026-12-20.json").write_text(json.dumps(latest))
        (root / "weeks" / "2026-12-13.json").write_text(json.dumps(older))
        (root / "trailer-targets.json").write_text(json.dumps([["Manual Target", None]]))
        os.chdir(root)

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.tmp.cleanup()

    def test_priority_order(self):
        seen = []
        for title, _year in trailers.targets(set()):
            if title not in seen:
                seen.append(title)
        self.assertEqual(seen, [
            "India Film One", "India Show One",
            "India Film Two", "India Show Two",
            "Abroad Film", "Abroad Show",
            "World Film NE", "World Show NE",
            "World Film EN", "World Show EN",
            "Manual Target", "Old India Film", "Older Only", "Old India Show",
        ])

    def test_no_theatrical_sources(self):
        source = (Path(__file__).parent / "trailers.py").read_text(encoding="utf-8")
        self.assertNotIn("the-numbers.com", source)
        self.assertNotIn("itunes.apple.com", source)
        self.assertNotIn("live_targets", source)


class AllocateTests(unittest.TestCase):
    def test_daily_cap_and_retry_reserve(self):
        queue = [(f"fresh{i}", ("Fresh", None)) for i in range(100)]
        self.assertEqual(len(trailers.allocate(queue, {}, trailers.LIMIT, 0)),
                         trailers.LIMIT)
        due = [("miss1", ("Miss One", None)), ("miss2", ("Miss Two", None))]
        misses = {"miss1": {}, "miss2": {}}
        batch = trailers.allocate(queue[:2] + due, misses, 3, 0)
        self.assertEqual([name for name, _ in batch], ["fresh0", "miss1", "miss2"])

    def test_limit_is_75(self):
        self.assertEqual(trailers.LIMIT, 75)


if __name__ == "__main__":
    unittest.main()
