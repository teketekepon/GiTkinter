import unittest
from dataclasses import dataclass

from gitkinter.graph import build_graph_layout


@dataclass(frozen=True)
class FakeCommit:
    commit_id: str
    parents: tuple[str, ...] = ()


class GraphLayoutTests(unittest.TestCase):
    def _assert_lane_continuity(self, commits: tuple[FakeCommit, ...]) -> None:
        layout = build_graph_layout(commits)
        self.assertEqual(len(layout.rows), len(commits))
        for index in range(len(layout.rows) - 1):
            current = layout.rows[index]
            nxt = layout.rows[index + 1]
            bottom_lanes = {
                *(current.pass_through),
                *((edge.to_col, edge.color_index) for edge in current.outgoing),
            }
            top_lanes = {
                *(nxt.pass_through),
                *((edge.from_col, edge.color_index) for edge in nxt.incoming),
            }
            self.assertEqual(
                bottom_lanes,
                top_lanes,
                f"Lane mismatch between row {index} ({current.commit.commit_id}) "
                f"and row {index + 1} ({nxt.commit.commit_id})",
            )

    def test_empty_commits(self) -> None:
        layout = build_graph_layout(())
        self.assertEqual(layout.rows, ())
        self.assertEqual(layout.max_columns, 0)

    def test_linear_history_uses_single_lane(self) -> None:
        commits = (
            FakeCommit("c3", ("c2",)),
            FakeCommit("c2", ("c1",)),
            FakeCommit("c1", ()),
        )
        layout = build_graph_layout(commits)
        self.assertEqual(layout.max_columns, 1)
        self.assertEqual([row.column for row in layout.rows], [0, 0, 0])
        self.assertEqual(layout.rows[0].incoming, ())
        self.assertEqual(len(layout.rows[0].outgoing), 1)
        self.assertEqual(layout.rows[-1].outgoing, ())
        self._assert_lane_continuity(commits)

    def test_branch_and_merge_layout(self) -> None:
        # m merges feature (f1) into main (m1), both descend from base (b0).
        commits = (
            FakeCommit("m", ("m1", "f1")),
            FakeCommit("f1", ("b0",)),
            FakeCommit("m1", ("b0",)),
            FakeCommit("b0", ()),
        )
        layout = build_graph_layout(commits)
        self.assertGreaterEqual(layout.max_columns, 2)
        self.assertEqual(len(layout.rows[0].outgoing), 2)
        self.assertEqual(len(layout.rows[3].incoming), 2)
        self._assert_lane_continuity(commits)

    def test_multiple_heads_and_orphan_roots(self) -> None:
        commits = (
            FakeCommit("tip_a", ("base",)),
            FakeCommit("tip_b", ("base",)),
            FakeCommit("base", ()),
            FakeCommit("orphan", ()),
        )
        layout = build_graph_layout(commits)
        self.assertGreaterEqual(layout.max_columns, 2)
        self._assert_lane_continuity(commits)
