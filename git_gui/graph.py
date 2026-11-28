"""Pure layout calculation for the commit graph."""

from dataclasses import dataclass
from typing import Protocol


GRAPH_PALETTE = (
    "#2154ae",  # blue
    "#1b7f4b",  # green
    "#b84a14",  # orange
    "#7c3aed",  # violet
    "#b91c4a",  # crimson
    "#0f766e",  # teal
    "#a16207",  # amber
    "#475569",  # slate
)


class GraphCommit(Protocol):
    @property
    def commit_id(self) -> str: ...

    @property
    def parents(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class GraphEdge:
    from_col: int
    to_col: int
    color_index: int


@dataclass(frozen=True)
class GraphRow[CommitT: GraphCommit]:
    commit: CommitT
    column: int
    color_index: int
    incoming: tuple[GraphEdge, ...]
    outgoing: tuple[GraphEdge, ...]
    pass_through: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class GraphLayout[CommitT: GraphCommit]:
    rows: tuple[GraphRow[CommitT], ...]
    max_columns: int


def _find_free_lane(lanes: list[tuple[str, int] | None], start: int = 0) -> int:
    for index in range(start, len(lanes)):
        if lanes[index] is None:
            return index
    for index in range(0, min(start, len(lanes))):
        if lanes[index] is None:
            return index
    lanes.append(None)
    return len(lanes) - 1


def build_graph_layout[CommitT: GraphCommit](commits: tuple[CommitT, ...]) -> GraphLayout[CommitT]:
    """Assign columns, colors, and connecting edges for commits in display order."""
    if not commits:
        return GraphLayout(rows=(), max_columns=0)

    lanes: list[tuple[str, int] | None] = []
    next_color = 0
    rows: list[GraphRow[CommitT]] = []
    max_columns = 1

    def allocate_color() -> int:
        nonlocal next_color
        color = next_color % len(GRAPH_PALETTE)
        next_color += 1
        return color

    for commit in commits:
        commit_id = commit.commit_id
        matching = [
            index for index, entry in enumerate(lanes)
            if entry is not None and entry[0] == commit_id
        ]

        incoming: list[GraphEdge] = []
        if matching:
            col = matching[0]
            assert lanes[col] is not None
            color_index = lanes[col][1]
            for match_col in matching:
                entry = lanes[match_col]
                assert entry is not None
                incoming.append(GraphEdge(from_col=match_col, to_col=col, color_index=entry[1]))
        else:
            col = _find_free_lane(lanes)
            color_index = allocate_color()

        matching_set = set(matching)
        pass_through = tuple(
            (index, entry[1])
            for index, entry in enumerate(lanes)
            if entry is not None and index not in matching_set
        )

        # Prepare lanes for the bottom half of this row.
        for match_col in matching:
            lanes[match_col] = None

        outgoing: list[GraphEdge] = []
        for parent_idx, parent_id in enumerate(commit.parents):
            if parent_idx == 0:
                lanes[col] = (parent_id, color_index)
                outgoing.append(GraphEdge(from_col=col, to_col=col, color_index=color_index))
                continue

            existing = next(
                (
                    index for index, entry in enumerate(lanes)
                    if entry is not None and entry[0] == parent_id
                ),
                None,
            )
            if existing is not None:
                existing_entry = lanes[existing]
                assert existing_entry is not None
                outgoing.append(GraphEdge(from_col=col, to_col=existing, color_index=existing_entry[1]))
            else:
                target_col = _find_free_lane(lanes, start=col + 1)
                branch_color = allocate_color()
                lanes[target_col] = (parent_id, branch_color)
                outgoing.append(GraphEdge(from_col=col, to_col=target_col, color_index=branch_color))

        # Trim trailing empty lanes so max width stays compact.
        while lanes and lanes[-1] is None:
            lanes.pop()

        used_cols = [col]
        used_cols.extend(edge.from_col for edge in incoming)
        used_cols.extend(edge.to_col for edge in outgoing)
        used_cols.extend(lane_col for lane_col, _ in pass_through)
        max_columns = max(max_columns, max(used_cols) + 1)

        rows.append(
            GraphRow(
                commit=commit,
                column=col,
                color_index=color_index,
                incoming=tuple(incoming),
                outgoing=tuple(outgoing),
                pass_through=pass_through,
            )
        )

    return GraphLayout(rows=tuple(rows), max_columns=max_columns)
