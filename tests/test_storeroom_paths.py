"""Test half-open corridor locks and compatible partial replenishment queues."""
from service.domain import storeroom_paths
from tests.test_domain_workflow import Workbench


class CorridorTests(Workbench):
    def setUp(self):
        super().setUp()
        self.catalog = {item["id"]: storeroom_paths.asset(item) for item in self.inventory["rows"][:-1]}
        self.rows = [storeroom_paths.measurement(row) for row in self.initial["measurements"]]
        data = self.steps[3]["data"]
        self.query = storeroom_paths.query({key: data[key] for key in storeroom_paths.REQUIRED})

    def test_equal_end_start_causes_no_path_lock_peak(self):
        self.assertEqual(storeroom_paths.analyze(self.catalog, self.rows), [])
        self.assertEqual(storeroom_paths.peaks([(1, 4, "x"), (4, 7, "y")]), (1, ["x"]))

    def test_peak_of_three_reports_residual_two_and_all_witnesses(self):
        left = self.rows[0]["start_at"]
        maximum = storeroom_paths.peaks([(left, left + 60, "x"), (left + 1, left + 20, "y"), (left + 2, left + 40, "z")])
        self.assertEqual(maximum, (left + 2, ["x", "y", "z"]))

    def test_replenishment_only_includes_unprocessed_boxes(self):
        row = self.rows[0] | {"boxes": 1}
        eligible = storeroom_paths.prioritize(self.catalog, [row, self.rows[1]], self.query, self.at)
        task = next(item for item in eligible if item["task"] == "archive-old-a")
        self.assertEqual(task["boxes"], 2)

    def test_competing_locks_cannot_appear_in_same_pick_list(self):
        self.catalog["crates-north"]["corridors"] = self.catalog["crates-west"]["corridors"][:]
        best = storeroom_paths.rank(self.catalog, self.rows, self.query, self.at)
        self.assertTrue(best)
        self.assertTrue(all(len(option["pick_order"]) == 1 for option in best))
        self.assertEqual(best[0]["id"], "crates-west")

    def test_corridor_sequence_is_part_of_transfer_authorization(self):
        row = self.rows[0] | {"corridors": ["east-turn", "pivot"]}
        issues = storeroom_paths.analyze(self.catalog, [row])
        self.assertEqual(issues[0]["rule"], "route_order")

    def test_open_quantity_overshoot_is_invariant_violation(self):
        issues = storeroom_paths.analyze(self.catalog, [self.rows[0] | {"boxes": 9}])
        self.assertEqual((issues[0]["rule"], issues[0]["residual"]), ("box_conservation", 6))
