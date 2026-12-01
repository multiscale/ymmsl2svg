"""The grid of ducts that conduits are routed over (see conduit_ducts).

The ducts form a graph: a column connects to the row above its timeline, and to the
rows below its neighbouring components; a row connects to the columns below it, and to
the columns at its ends. The graph only depends on the layout of the timelines, not on
the conduits.
"""

import itertools
from typing import TYPE_CHECKING

from ymmsl.v0_2 import Reference

from ymmsl2svg.conduit_ducts import Attachment, Duct, HorizontalDuct, VerticalDuct

if TYPE_CHECKING:
    from ymmsl2svg.timeline_block import TimelineBlock

COLUMN_TOP = -1e6
"""Attachment key of the top end of a column (where it meets the row above)."""
COLUMN_ROW_BELOW = 1e6
"""Attachment key in a column of the row below a neighbouring component."""


class DuctGrid:
    """The ducts of a model and how they connect, independent of any conduit."""

    def __init__(self, top_duct: HorizontalDuct, root: "TimelineBlock") -> None:
        """Create the grid of the root timeline `root`, below the root row
        `top_duct`."""
        self._order: dict[VerticalDuct, int] = {}
        """Order of all columns from left to right, used as attachment key in rows."""
        self._depth: dict[Duct, int] = {top_duct: 0}
        """Nesting depth of the timeline of each column, or below each row."""
        self._number_columns(root, itertools.count(), 0)
        self.root_ends = (-1, len(self._order))
        """Attachment keys of the left and right end of the root row."""

        self._links: dict[Duct, list[tuple[Attachment, Duct, Attachment]]] = {}
        """Per duct: (exit, neighbouring duct, entry into the neighbour)."""
        self._components_below: dict[Duct, set[Reference]] = {}
        """Per row below a component: that component and all components below it."""
        self._left_column_order: dict[Duct, int] = {}
        """Per row below a component: order of the column left of that component."""
        self._add_links(root)

    def links(self, duct: Duct) -> list[tuple[Attachment, Duct, Attachment]]:
        """Neighbours of a duct: (exit, neighbouring duct, entry into the
        neighbour)."""
        return self._links.get(duct, [])

    def depth(self, duct: Duct) -> int:
        """Nesting depth of the timeline of a column, or below a row (0 for the root
        timeline and its row)."""
        return self._depth[duct]

    def order(self, duct: Duct) -> int:
        """Position of a duct from left to right: the order of a column, or of the
        column left of the component above a row (-1 for the root row)."""
        if isinstance(duct, VerticalDuct):
            return self._order[duct]
        return self._left_column_order.get(duct, -1)

    def components_below(self, duct: Duct) -> set[Reference] | None:
        """For a row below a component: that component and all components below it,
        None for other ducts."""
        return self._components_below.get(duct)

    def _number_columns(self, timeline: "TimelineBlock", counter, depth: int) -> None:
        """Number the columns of a timeline and its subtimelines from left to right,
        and register the depth of all ducts."""
        for i, column in enumerate(timeline.vertical_ducts):
            self._order[column] = next(counter)
            self._depth[column] = depth
            if i < len(timeline.components):
                component = timeline.components[i]
                self._depth[component.subtimeline_duct] = depth + 1
                for subtimeline in component.subtimelines:
                    self._number_columns(subtimeline, counter, depth + 1)

    def _link(self, a: Duct, exit_a: Attachment, b: Duct, entry_b: Attachment) -> None:
        """Connect two ducts, in both directions."""
        self._links.setdefault(a, []).append((exit_a, b, entry_b))
        self._links.setdefault(b, []).append((entry_b, a, exit_a))

    def _add_links(self, timeline: "TimelineBlock") -> None:
        """Connect the ducts of a timeline and its subtimelines."""
        row = timeline.top_duct
        for column in timeline.vertical_ducts:
            self._link(
                column,
                Attachment(COLUMN_TOP, None),
                row,
                Attachment(self._order[column], "down", column),
            )
        for i, component in enumerate(timeline.components):
            if not component.subtimelines:
                continue
            row_below = component.subtimeline_duct
            left, right = timeline.vertical_ducts[i], timeline.vertical_ducts[i + 1]
            self._link(
                row_below,
                Attachment(self._order[left], None),
                left,
                Attachment(COLUMN_ROW_BELOW, "right", row_below),
            )
            self._link(
                row_below,
                Attachment(self._order[right], None),
                right,
                Attachment(COLUMN_ROW_BELOW, "left", row_below),
            )
            below = {component.component.name}
            for subtimeline in component.subtimelines:
                below.update(subtimeline.map_components())
                self._add_links(subtimeline)
            self._components_below[row_below] = below
            self._left_column_order[row_below] = self._order[left]
