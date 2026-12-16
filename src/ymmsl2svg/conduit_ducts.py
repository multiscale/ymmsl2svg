"""Data classes for the ducts that conduits run through, and the routes through them.

Ducts are the open strips between components:

- A VerticalDuct runs between two components of a timeline: each component sits
  between its left_duct and its right_duct.
- A HorizontalDuct runs across the whole model at the top of a TimelineLayer: it is
  the top_duct of all timelines in that layer, and is crossed by the vertical ducts of
  the layers above that reach down to it. The root top duct is ModelBlock.top_duct.

A duct is a set of parallel lanes, and grows with the number of lanes. Each lane holds
one or more conduit groups (ConduitGroup) that don't overlap.

A ConduitRoute is the route of one conduit: one Step per duct it goes through, with
the Attachments where it enters and leaves that duct. The router (see conduit_router)
finds the routes and assigns the lanes. How the ducts connect to each other is in
conduit_duct_grid.
"""

from dataclasses import dataclass, field
from typing import Literal

import svg
from ymmsl.v0_2 import Conduit, Reference

from ymmsl2svg.settings import settings

Side = Literal["left", "right", "up", "down"]
"""Direction in which a conduit leaves a lane, perpendicular to the lane."""


ConduitGroup = Reference
"""Sending port (component name + port name) of a group of conduits: usually one
conduit, or several for a multicast in yMMSL.

A group is drawn as one (branching) line, so it gets one lane in each duct it goes
through.
"""


@dataclass(frozen=True)
class Attachment:
    """Point where a conduit group enters or leaves a duct, seen from inside that duct.

    Each Step of a route has two: its entry and its exit. They are at a port for the
    first and last Step of the route, and at the junction with the next duct for the
    Steps in between. The duct assigns lanes from the attachments of all groups that
    pass through it. Attachments are created before the layout, so they only give an
    order along the duct, not a coordinate.
    """

    key: int
    """Position along the duct, only used to order attachments (not a coordinate): y
    order for a VerticalDuct, x order for a HorizontalDuct (see ConduitRouter). An
    integer, so comparisons are exact: positions in between two others get odd keys
    (see DuctGrid.key)."""
    side: Side | None
    """Side the group leaves its lane to, None if it continues along the lane out of the
    end of the duct. At a junction between two ducts, the sides depend on the route, so
    they are set once it is found (see RouteItem.steps in conduit_router)."""
    via: "Duct | None" = None
    """Duct that the group goes into here, if the order of its lanes refines the order
    of the attachments: the lanes of a vertical duct below a horizontal duct, or of a
    horizontal duct that a vertical duct crosses. Lanes must be assigned in that duct
    first."""


@dataclass
class Lane:
    """A lane in a duct, holding one or more conduit groups that don't overlap."""

    duct: "Duct"
    """Duct this lane is in."""
    index: int
    """Index in the duct: 0 is the left-most (VerticalDuct) or top-most
    (HorizontalDuct) lane."""
    groups: list[ConduitGroup] = field(default_factory=list)
    """Groups using this lane."""

    @property
    def offset(self) -> float:
        """Distance of this lane from the left/top edge of its duct."""
        return (self.index + 0.5) * settings.lane_margin

    @property
    def pos(self) -> float:
        """x (VerticalDuct) or y (HorizontalDuct) coordinate of this lane."""
        start = self.duct.y if self.duct.horizontal else self.duct.x
        return start + self.offset


class Duct:
    """Base class for ducts: a set of parallel lanes, each holding one or more conduit
    groups that don't overlap.

    Its width (VerticalDuct) or height (HorizontalDuct) is the number of lanes times
    settings.lane_margin (see size). Ducts are not drawn: only the position of their
    lanes is needed, so they have no length.
    """

    horizontal: bool
    """Direction of the lanes."""
    before: Side
    """Side of lane 0: left for a VerticalDuct, up for a HorizontalDuct. A group leaving
    its lane to this side crosses all lanes with a lower index."""
    after: Side
    """Side of the last lane: right for a VerticalDuct, down for a HorizontalDuct. A
    group leaving its lane to this side crosses all lanes with a higher index."""

    def __init__(self) -> None:
        self.lanes: list[Lane] = []
        """Lanes, from lane 0 on (see set_lanes)."""
        self.attachments: dict[ConduitGroup, list[Attachment]] = {}
        """Where each conduit group enters and leaves this duct (see attach)."""
        self._lane_of: dict[ConduitGroup, Lane] = {}

    @property
    def size(self) -> float:
        """Width (VerticalDuct) or height (HorizontalDuct) needed for all lanes."""
        return len(self.lanes) * settings.lane_margin

    def attach(self, group: ConduitGroup, attachment: Attachment) -> None:
        """Register that `group` enters or leaves this duct at `attachment`."""
        self.attachments.setdefault(group, []).append(attachment)

    def lane_of(self, group: ConduitGroup) -> Lane:
        """Lane assigned to a group."""
        return self._lane_of[group]

    def set_lanes(self, lanes: list[list[ConduitGroup]]) -> None:
        """Set the lanes of this duct, given the conduit groups on each lane (from lane
        0 on)."""
        self.lanes = [Lane(self, i, groups) for i, groups in enumerate(lanes)]
        self._lane_of = {group: lane for lane in self.lanes for group in lane.groups}


class VerticalDuct(Duct):
    """Duct between two components of a timeline, with vertical lanes.

    A timeline with N components has N + 1 of these (TimelineBlock.vertical_ducts):
    each component sits between its left_duct and its right_duct. A timeline without
    components has 2, one at each end.
    """

    horizontal = False
    before = "left"
    after = "right"
    x: float = 0
    """x-position of the left edge (set by TimelineBlock.calc_position)."""

    @property
    def width(self) -> float:
        """Width of this duct: wide enough for all lanes."""
        return self.size


class HorizontalDuct(Duct):
    """Duct across the whole model at the top of a TimelineLayer, with horizontal lanes.

    It is the top_duct of all timelines in that layer (owned by the TimelineLayer). The
    vertical ducts of the layers above that reach down to it cross it, and split it into
    regions (see conduit_duct_grid). The root top duct is ModelBlock.top_duct.
    """

    horizontal = True
    before = "up"
    after = "down"
    y: float = 0
    """y-position of the top edge (set by TimelineLayer.calc_position)."""
    n_model_port_lanes_beside: int = 0
    """Number of lanes at the bottom of this duct that are only used where their
    conduits enter or leave the model, not above the components, so they don't add to
    its height. Only set for the root top duct, for the model ports (see
    ConduitRouter.max_model_port_lanes_beside)."""

    @property
    def height(self) -> float:
        """Height of this duct above the components: all lanes but the model port lanes
        beside them (see n_model_port_lanes_beside). Use size for the bottom of the
        last lane."""
        return self.size - self.n_model_port_lanes_beside * settings.lane_margin

    @property
    def model_port_lanes_beside(self) -> list[Lane]:
        """The bottom n_model_port_lanes_beside lanes, which lie beside the components
        of the root timeline (see n_model_port_lanes_beside)."""
        return self.lanes[len(self.lanes) - self.n_model_port_lanes_beside :]


@dataclass
class Step:
    """Part of a route that goes through one duct: where it enters and leaves it.

    The entry of the first Step and the exit of the last Step are at the ports, the
    others are at the junctions between ducts.
    """

    duct: Duct
    entry: Attachment
    """Where the route enters the duct."""
    exit: Attachment
    """Where the route leaves the duct."""


@dataclass
class ConduitRoute:
    """Route of a single conduit over the grid: one Step per duct it goes through."""

    conduit: Conduit
    group: ConduitGroup
    """Group of the conduit, which determines its lane in each duct."""
    steps: list[Step]
    """Ducts the conduit goes through, from sender to receiver."""

    def to_svg(self, start: tuple[float, float], end: tuple[float, float]) -> svg.Path:
        """Draw the route from the sending port at `start` to the receiving port at
        `end`."""
        x, y = start
        path: list[svg.PathData] = [svg.M(x, y)]
        # Move along the lane of the previous duct to the lane of the next one
        for step in self.steps:
            pos = step.duct.lane_of(self.group).pos
            if step.duct.horizontal:
                y = pos
            else:
                x = pos
            path.append(svg.L(x, y))
        # Move along the last lane until level with the end port, then to the port
        if self.steps[-1].duct.horizontal:
            x = end[0]
        else:
            y = end[1]
        path.append(svg.L(x, y))
        path.append(svg.L(*end))
        return svg.Path(d=path, class_=["conduit"])
