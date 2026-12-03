"""The grid of ducts that conduits are routed over (see conduit_ducts).

DuctGrid connects the ducts into a graph, based on the layout of the timelines only
(not on the conduits):

- Each vertical duct connects at its top to the top duct of its timeline.
- Each subtimeline duct connects at its two ends to the left_duct and right_duct of
  its component.

It also gives the nesting depth and the left-to-right order of each duct, which the
router uses for the attachment keys and the order of assigning lanes.
"""

import itertools
from typing import TYPE_CHECKING

from ymmsl.v0_2 import Reference

from ymmsl2svg.conduit_ducts import Attachment, Duct, HorizontalDuct, VerticalDuct

if TYPE_CHECKING:
    from ymmsl2svg.timeline_block import TimelineBlock

VERTICAL_DUCT_TOP = -(10**6)
"""Attachment key of the top end of a vertical duct (where it meets the top duct of its
timeline)."""
SUBTIMELINE_DUCT_END = 10**6
"""Attachment key in a vertical duct where the subtimeline duct of a neighbouring
component ends."""


class DuctGrid:
    """The ducts of a model and how they connect, independent of any conduit."""

    def __init__(self, top_duct: HorizontalDuct, root: "TimelineBlock") -> None:
        """Create the grid of the root timeline `root`, with `top_duct` above it."""
        self._order: dict[VerticalDuct, int] = {}
        """Order of all vertical ducts from left to right (see key)."""
        self._depth: dict[Duct, int] = {top_duct: 0}
        """Nesting depth of the timeline of each vertical duct, or below each horizontal
        duct."""
        self._number_vertical_ducts(root, itertools.count(), 0)
        self.root_ends = (-2, 2 * len(self._order))
        """Attachment keys of the left and right end of the root top duct."""

        self._links: dict[Duct, list[tuple[Attachment, Duct, Attachment]]] = {}
        """Per duct: (exit, neighbouring duct, entry into the neighbour)."""
        self._components_below: dict[Duct, set[Reference]] = {}
        """Per subtimeline duct: its component and all components below it."""
        self._left_duct_order: dict[Duct, int] = {}
        """Per subtimeline duct: order of the left duct of its component."""
        self._add_links(root)

    def links(self, duct: Duct) -> list[tuple[Attachment, Duct, Attachment]]:
        """Neighbours of a duct: (exit, neighbouring duct, entry into the
        neighbour)."""
        return self._links.get(duct, [])

    def depth(self, duct: Duct) -> int:
        """Nesting depth of the timeline of a vertical duct, or below a horizontal duct
        (0 for the root timeline and its top duct)."""
        return self._depth[duct]

    def order(self, duct: Duct) -> int:
        """Position of a duct from left to right: the order of a vertical duct, or of
        the left duct of the component above a subtimeline duct (-1 for the root top
        duct)."""
        if isinstance(duct, VerticalDuct):
            return self._order[duct]
        return self._left_duct_order.get(duct, -1)

    def key(self, vertical_duct: VerticalDuct) -> int:
        """Attachment key of a vertical duct in a horizontal duct: twice its order, so
        that a point in between two vertical ducts has an (odd) integer key too."""
        return 2 * self._order[vertical_duct]

    def components_below(self, duct: Duct) -> set[Reference] | None:
        """For a subtimeline duct: its component and all components below it, None for
        other ducts."""
        return self._components_below.get(duct)

    def _number_vertical_ducts(
        self, timeline: "TimelineBlock", counter, depth: int
    ) -> None:
        """Number the vertical ducts of a timeline and its subtimelines from left to
        right, and register the depth of all ducts."""
        for i, vertical_duct in enumerate(timeline.vertical_ducts):
            self._order[vertical_duct] = next(counter)
            self._depth[vertical_duct] = depth
            if i < len(timeline.components):
                component = timeline.components[i]
                self._depth[component.subtimeline_duct] = depth + 1
                for subtimeline in component.subtimelines:
                    self._number_vertical_ducts(subtimeline, counter, depth + 1)

    def _link(self, a: Duct, exit_a: Attachment, b: Duct, entry_b: Attachment) -> None:
        """Connect two ducts, in both directions."""
        self._links.setdefault(a, []).append((exit_a, b, entry_b))
        self._links.setdefault(b, []).append((entry_b, a, exit_a))

    def _add_links(self, timeline: "TimelineBlock") -> None:
        """Connect the ducts of a timeline and its subtimelines."""
        top_duct = timeline.top_duct
        for vertical_duct in timeline.vertical_ducts:
            self._link(
                vertical_duct,
                Attachment(VERTICAL_DUCT_TOP, None),
                top_duct,
                Attachment(self.key(vertical_duct), "down", vertical_duct),
            )
        for i, component in enumerate(timeline.components):
            if not component.subtimelines:
                continue
            subtimeline_duct = component.subtimeline_duct
            left, right = timeline.vertical_ducts[i], timeline.vertical_ducts[i + 1]
            self._link(
                subtimeline_duct,
                Attachment(self.key(left), None),
                left,
                Attachment(SUBTIMELINE_DUCT_END, "right", subtimeline_duct),
            )
            self._link(
                subtimeline_duct,
                Attachment(self.key(right), None),
                right,
                Attachment(SUBTIMELINE_DUCT_END, "left", subtimeline_duct),
            )
            below = {component.component.name}
            for subtimeline in component.subtimelines:
                below.update(subtimeline.map_components())
                self._add_links(subtimeline)
            self._components_below[subtimeline_duct] = below
            self._left_duct_order[subtimeline_duct] = self._order[left]
