"""The grid of ducts that conduits are routed over (see conduit_ducts).

DuctGrid connects the ducts into a graph, based on the layout of the timelines only
(not on the conduits):

- Each vertical duct connects to the horizontal duct of its TimelineLayer at its top
  end, and to the horizontal ducts of the layers below that it crosses, down to the
  deepest timeline below it. These are all the links: each is between a vertical and
  a horizontal duct.

The vertical ducts that cross a horizontal duct split it into regions. A region below
a component with subtimelines may only be used by conduits to or from that component
or a component below it. The other regions (below a component without subtimelines,
or between timelines) are closed for now: they are meant for conduits between
matching timelines, which are not supported yet.

DuctGrid also gives the nesting depth and the left-to-right order of each duct, which
the router uses for the attachment keys and the order of assigning lanes.
"""

import itertools
from typing import TYPE_CHECKING

from ymmsl.v0_2 import Reference

from ymmsl2svg.conduit_ducts import Attachment, Duct, HorizontalDuct, VerticalDuct

if TYPE_CHECKING:
    from ymmsl2svg.timeline_block import TimelineBlock


def layer_duct_key(levels: int) -> int:
    """Attachment key in a vertical duct where it meets the horizontal duct `levels`
    layers below its timeline: below the ports of components `levels - 1` levels deeper,
    and above those of components `levels` levels deeper (see
    ConduitRouter._side_port_ducts). For 0, that is its top end."""
    return (2 * levels - 1) * 10**6


VERTICAL_DUCT_TOP = layer_duct_key(0)
"""Attachment key of the top end of a vertical duct, at the top duct of its timeline."""


class DuctGrid:
    """The ducts of a model and how they connect, independent of any conduit."""

    def __init__(self, root: "TimelineBlock") -> None:
        """Create the grid of the root timeline `root`."""
        self.layer_ducts: list[HorizontalDuct] = []
        """Horizontal duct of each layer, from the top (the root top duct) down."""
        self._order: dict[VerticalDuct, int] = {}
        """Order of all vertical ducts from left to right (see key)."""
        self._depth: dict[Duct, int] = {}
        """Nesting depth of the timeline of each vertical duct, or of the layer of each
        horizontal duct."""
        self._reach: dict[VerticalDuct, int] = {}
        """Deepest layer that each vertical duct crosses: the depth of the deepest
        timeline below its own timeline."""
        self._regions: dict[Duct, list[tuple[int, int, set[Reference]]]] = {}
        """Per horizontal duct below the root: its regions from left to right, as the
        keys of the vertical ducts on either side and the components whose conduits may
        use the region (see module docs)."""
        self._number_vertical_ducts(root, itertools.count(), 0)
        self.root_ends = (-2, 2 * len(self._order))
        """Attachment keys of the left and right end of the root top duct."""

        self._links: dict[Duct, list[tuple[Attachment, Duct, Attachment]]] = {}
        """Per duct: (exit, neighbouring duct, entry into the neighbour)."""
        self._link(root)

    def links(self, duct: Duct) -> list[tuple[Attachment, Duct, Attachment]]:
        """Neighbours of a duct: (exit, neighbouring duct, entry into the
        neighbour)."""
        return self._links.get(duct, [])

    def depth(self, duct: Duct) -> int:
        """Nesting depth of the timeline of a vertical duct, or of the layer of a
        horizontal duct (0 for the root timeline and its top duct)."""
        return self._depth[duct]

    def order(self, duct: Duct) -> int:
        """Position of a vertical duct from left to right (-1 for horizontal ducts,
        which span the whole model)."""
        if isinstance(duct, VerticalDuct):
            return self._order[duct]
        return -1

    def key(self, vertical_duct: VerticalDuct) -> int:
        """Attachment key of a vertical duct in a horizontal duct: twice its order, so
        that a point in between two vertical ducts has an (odd) integer key too."""
        return 2 * self._order[vertical_duct]

    def regions(self, duct: Duct) -> list[tuple[int, int, set[Reference]]]:
        """Regions of a horizontal duct below the root (see module docs): the keys of
        the vertical ducts on either side, and the components whose conduits may use
        the region. Empty for the root top duct and vertical ducts."""
        return self._regions.get(duct, [])

    def passes_under(self, duct: Duct, a: int, b: int) -> list[set[Reference]]:
        """For a stretch of a duct between keys `a` and `b`: per region that it runs
        through, the components whose conduits may use that region."""
        lo, hi = min(a, b), max(a, b)
        return [
            below
            for left, right, below in self.regions(duct)
            if left < hi and lo < right
        ]

    def _number_vertical_ducts(
        self, timeline: "TimelineBlock", counter, depth: int
    ) -> int:
        """Number the vertical ducts of a timeline and its subtimelines from left to
        right, collect the horizontal duct of each layer, and register the depth of all
        ducts.

        Returns:
            The depth of the deepest timeline in or below `timeline`.
        """
        if depth == len(self.layer_ducts):
            self.layer_ducts.append(timeline.top_duct)
            self._depth[timeline.top_duct] = depth
        deepest = depth
        for i, vertical_duct in enumerate(timeline.vertical_ducts):
            self._order[vertical_duct] = next(counter)
            self._depth[vertical_duct] = depth
            if i < len(timeline.components):
                for subtimeline in timeline.components[i].subtimelines:
                    deepest = max(
                        deepest,
                        self._number_vertical_ducts(subtimeline, counter, depth + 1),
                    )
        for vertical_duct in timeline.vertical_ducts:
            self._reach[vertical_duct] = deepest
        return deepest

    def _link(self, root: "TimelineBlock") -> None:
        """Connect each horizontal duct to the vertical ducts that meet it, and split it
        into regions at the vertical ducts that cross it.

        The sides of the attachments depend on the direction that a route goes on, so
        they are left open here (see ConduitRouter._set_junction_sides). Lanes are
        assigned first in a vertical duct at its top end, and in a horizontal duct
        where a vertical duct crosses it (see ConduitRouter._assignment_order), so that
        duct refines the order in the other (see Attachment.via).
        """
        vertical_ducts = sorted(self._order, key=self._order.__getitem__)
        open_below = self._open_regions(root)
        for depth, layer_duct in enumerate(self.layer_ducts):
            ducts = [
                d for d in vertical_ducts if self._depth[d] <= depth <= self._reach[d]
            ]
            for vertical_duct in ducts:
                levels = depth - self._depth[vertical_duct]
                top = levels == 0  # At the top end of the vertical duct
                in_layer_duct = Attachment(
                    self.key(vertical_duct), None, vertical_duct if top else None
                )
                in_vertical = Attachment(
                    layer_duct_key(levels), None, None if top else layer_duct
                )
                self._links.setdefault(layer_duct, []).append(
                    (in_layer_duct, vertical_duct, in_vertical)
                )
                self._links.setdefault(vertical_duct, []).append(
                    (in_vertical, layer_duct, in_layer_duct)
                )
            if depth == 0:
                continue  # The root top duct is open everywhere
            crossing = [d for d in ducts if self._depth[d] < depth]
            regions = []
            for left, right in itertools.pairwise(crossing):
                # Only a component one layer up is directly above this duct
                below: set[Reference] = set()
                if self._depth[left] == depth - 1:
                    below = open_below.get((left, right), set())
                regions.append((self.key(left), self.key(right), below))
            self._regions[layer_duct] = regions

    def _open_regions(
        self, timeline: "TimelineBlock"
    ) -> dict[tuple[VerticalDuct, VerticalDuct], set[Reference]]:
        """For each component with subtimelines in or below `timeline`: (its left and
        right duct) and the component with all components below it."""
        result = {}
        for component in timeline.components:
            if component.subtimelines:
                below = {component.component.name}
                for subtimeline in component.subtimelines:
                    below.update(subtimeline.map_components())
                    result.update(self._open_regions(subtimeline))
                result[component.left_duct, component.right_duct] = below
        return result
