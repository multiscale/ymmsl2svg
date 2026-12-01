"""Ducts: the open strips between components that conduits run through.

- A VerticalDuct runs between two components of a timeline: each component sits
  between its left_duct and its right_duct.
- A HorizontalDuct runs above a timeline: it is the top_duct of that timeline, and the
  subtimeline_duct of the component above it. The root top duct is
  ModelBlock.top_duct.

A duct is a set of parallel lanes, and grows with the number of lanes. Each lane holds
one or more conduit groups that don't overlap. The router (see conduit_router) tells
each duct where the groups enter and leave it (Attachment), and from those the duct
assigns the lanes (Duct.assign_lanes). How the ducts connect to each other is in
conduit_duct_grid.
"""

import itertools
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

import svg

from ymmsl2svg.base import SvgBlock
from ymmsl2svg.settings import settings

if TYPE_CHECKING:
    from ymmsl2svg.conduit_router import ConduitGroup
    from ymmsl2svg.timeline_block import TimelineBlock


Side = Literal["left", "right", "up", "down"]
"""Direction in which a conduit leaves a lane, perpendicular to the lane."""


@dataclass(frozen=True)
class Attachment:
    """Point where a conduit group enters or leaves a duct, seen from inside that duct.

    Each Step of a route has two: its entry and its exit. They are at a port for the
    first and last Step of the route, and at the junction with the next duct for the
    Steps in between. The duct assigns lanes from the attachments of all groups that
    pass through it. Attachments are created before the layout, so they only give an
    order along the duct, not a coordinate.
    """

    key: float
    """Position along the duct, only used to order attachments (not a coordinate): y
    order for a VerticalDuct, x order for a HorizontalDuct (see ConduitRouter)."""
    side: Side | None
    """Side the group leaves its lane to, None if it continues along the lane out of the
    end of the duct."""
    via: "Duct | None" = None
    """Duct that the group goes into here, if the order of its lanes refines the order
    of the attachments: the lanes of a vertical duct below a horizontal duct, or of a
    subtimeline duct next to a vertical duct. Lanes must be assigned in that duct
    first."""


@dataclass(eq=False)
class Lane:
    """A lane in a duct, holding one or more conduit groups that don't overlap."""

    duct: "Duct"
    """Duct this lane is in."""
    index: int
    """Index in the duct: 0 is the left-most (VerticalDuct) or top-most
    (HorizontalDuct) lane."""
    groups: list["ConduitGroup"] = field(default_factory=list)
    """Groups using this lane."""

    @property
    def offset(self) -> float:
        """Distance of this lane from the left/top edge of its duct."""
        return (self.index + 0.5) * settings.lane_margin

    @property
    def local_pos(self) -> float:
        """x (VerticalDuct) or y (HorizontalDuct) coordinate in the duct's frame."""
        start = self.duct.y if self.duct.horizontal else self.duct.x
        return start + self.offset

    @property
    def pos(self) -> float:
        """x (VerticalDuct) or y (HorizontalDuct) coordinate in the model's frame."""
        x, y = self.duct.frame_origin
        return self.local_pos + (y if self.duct.horizontal else x)


class Duct(SvgBlock):
    """Base class for ducts: a set of parallel lanes, each holding one or more conduit
    groups that don't overlap.

    Its width (VerticalDuct) or height (HorizontalDuct) is the number of lanes times
    settings.lane_margin (see size).
    """

    horizontal: bool
    """Direction of the lanes."""
    before: Side
    """Side towards lane 0: a group leaving its lane to this side passes all lanes with
    a lower index."""
    after: Side
    """Side towards the last lane."""

    def __init__(self, frame: "TimelineBlock | None") -> None:
        super().__init__()
        self.frame = frame
        """Timeline whose frame self.x and self.y are in, None for the model's frame."""
        self.lanes: list[Lane] = []
        """Lanes, see assign_lanes."""
        self._attachments: dict[ConduitGroup, list[Attachment]] = {}
        """Where each group enters/leaves this duct."""
        self._lane_of: dict[ConduitGroup, Lane] = {}
        self._preferred: dict[ConduitGroup, int] = {}
        """Preferred lane index per group, see assign_lanes."""
        self._spans: dict[ConduitGroup, tuple[float, float]] = {}
        """Cache for _span."""

    @property
    def frame_origin(self) -> tuple[float, float]:
        """Position of the frame of this duct, in the frame of the model."""
        return self.frame.origin if self.frame is not None else (0, 0)

    @property
    def size(self) -> float:
        """Width (VerticalDuct) or height (HorizontalDuct) needed for all lanes."""
        return len(self.lanes) * settings.lane_margin

    def attach(self, group: "ConduitGroup", attachment: Attachment) -> None:
        """Register that `group` enters or leaves this duct at `attachment`."""
        self._attachments.setdefault(group, []).append(attachment)

    def lane_of(self, group: "ConduitGroup") -> Lane:
        """Lane assigned to a group."""
        return self._lane_of[group]

    def _key(self, group: "ConduitGroup", attachment: Attachment) -> float:
        """Order of an attachment of a group, refined by its lane in attachment.via."""
        if attachment.via is None:
            return attachment.key
        return attachment.key + (attachment.via.lane_of(group).index + 0.5) * 1e-3

    def _span(self, group: "ConduitGroup") -> tuple[float, float]:
        """First and last attachment of a group along the duct (cached while assigning
        lanes, as the lanes of attachment.via don't change by then)."""
        span = self._spans.get(group)
        if span is None:
            keys = [self._key(group, a) for a in self._attachments[group]]
            span = self._spans[group] = (min(keys), max(keys))
        return span

    def assign_lanes(
        self,
        preferred: dict["ConduitGroup", int] | None = None,
        pinned: list[tuple["ConduitGroup", int]] | None = None,
    ) -> None:
        """Assign a lane to each group, using as few lanes and crossings as possible.

        Pinned groups come first, each in the lane with its index, or the first lane
        after it that it doesn't overlap with other pinned groups in. For the other
        groups, first each group gets its own lane. These are ordered to minimise
        crossings, then the distance of groups to their preferred lane index, and then
        the length of the conduits leaving the lanes sideways. Then groups move into the
        free parts of other lanes, including the pinned ones, as long as that doesn't
        add crossings (see _merge).

        Finally, empty lanes are added at the start if that moves groups to their
        preferred lane.

        Args:
            preferred: Preferred lane index per group, for groups that continue in
                another duct at the same height: they go straight if their index is the
                same.
            pinned: (group, lane index) for groups whose lane is fixed, in order of
                priority.
        """
        self._preferred = preferred or {}
        self._spans = {}
        pinned_lanes: list[list[ConduitGroup]] = []
        for group, index in pinned or []:
            while index < len(pinned_lanes) and self._overlap(
                pinned_lanes[index], [group]
            ):
                index += 1
            while len(pinned_lanes) <= index:
                pinned_lanes.append([])
            pinned_lanes[index].append(group)
        pinned_groups = {group for lane in pinned_lanes for group in lane}

        others = sorted(set(self._attachments) - pinned_groups, key=self._span)
        lanes = [[group] for group in self._order(others)]
        lanes = self._merge(pinned_lanes + lanes, len(pinned_lanes))
        # Start with empty lanes (after the pinned ones) if all groups with a preferred
        # lane are before it
        shifts = [
            self._preferred[group] - i
            for i, lane in enumerate(lanes)
            for group in lane
            if group in self._preferred
        ]
        if shifts and min(shifts) > 0:
            n = len(pinned_lanes)
            lanes = lanes[:n] + [[] for _ in range(min(shifts))] + lanes[n:]
        self.lanes = [Lane(self, i, lane) for i, lane in enumerate(lanes)]
        self._lane_of = {group: lane for lane in self.lanes for group in lane.groups}

    def _merge(
        self, lanes: list[list["ConduitGroup"]], fixed: int
    ) -> list[list["ConduitGroup"]]:
        """Move groups into other lanes where they fit, to use fewer lanes.

        The groups of a lane move into the first lane (from the start) that they don't
        overlap with, if that doesn't add crossings or move groups away from their
        preferred lane. The first `fixed` lanes stay where they are.
        """

        def cost(lanes: list[list["ConduitGroup"]]) -> tuple[int, int]:
            misaligned = sum(
                abs(i - self._preferred[group])
                for i, lane in enumerate(lanes)
                for group in lane
                if group in self._preferred
            )
            return self._total_crossings(lanes), misaligned

        merged = True
        while merged:
            merged = False
            current = cost(lanes)
            for j in range(fixed, len(lanes)):
                for i in range(len(lanes)):
                    if i == j or self._overlap(lanes[i], lanes[j]):
                        continue
                    candidate = [
                        lane + lanes[j] if k == i else lane
                        for k, lane in enumerate(lanes)
                        if k != j
                    ]
                    if cost(candidate) <= current:
                        lanes = candidate
                        merged = True
                        break
                if merged:
                    break
        return lanes

    def _overlap(
        self, first: list["ConduitGroup"], second: list["ConduitGroup"]
    ) -> bool:
        """Whether any group of `first` overlaps with any group of `second`."""
        for a, b in itertools.product(first, second):
            lo_a, hi_a = self._span(a)
            lo_b, hi_b = self._span(b)
            if lo_a <= hi_b and lo_b <= hi_a:
                return True
        return False

    def _crossings(
        self, first: list["ConduitGroup"], second: list["ConduitGroup"]
    ) -> int:
        """Number of crossings between two lanes, when `first` is before `second`.

        A conduit leaving `second` to the `before` side crosses `first`, if `first` is
        occupied at that point (and vice versa). Conduits that touch count as crossing.
        """
        crossings = 0
        for a, b in itertools.product(first, second):
            lo_a, hi_a = self._span(a)
            lo_b, hi_b = self._span(b)
            for attachment in self._attachments[b]:
                key = self._key(b, attachment)
                if attachment.side == self.before and lo_a <= key <= hi_a:
                    crossings += 1
            for attachment in self._attachments[a]:
                key = self._key(a, attachment)
                if attachment.side == self.after and lo_b <= key <= hi_b:
                    crossings += 1
        return crossings

    def _total_crossings(self, lanes: list[list["ConduitGroup"]]) -> int:
        """Number of crossings with the groups in `lanes` on consecutive lanes."""
        return sum(
            self._crossings(lanes[i], lanes[j])
            for i in range(len(lanes))
            for j in range(i + 1, len(lanes))
        )

    def _stub_balance(self, group: "ConduitGroup") -> int:
        """How much a group wants to be at the end rather than at the start: the number
        of conduits leaving it to the `after` side minus those leaving to `before`."""
        sides = [attachment.side for attachment in self._attachments[group]]
        return sides.count(self.after) - sides.count(self.before)

    def _order(self, groups: list["ConduitGroup"]) -> list["ConduitGroup"]:
        """Order of groups (each on its own lane) with the lowest cost, see
        assign_lanes."""
        n = len(groups)
        crossings = [
            [
                self._crossings([groups[i]], [groups[j]]) if i != j else 0
                for j in range(n)
            ]
            for i in range(n)
        ]
        balance = [self._stub_balance(group) for group in groups]

        preferred = [self._preferred.get(group) for group in groups]

        def cost(order: tuple[int, ...] | list[int]) -> tuple[int, int, int]:
            n_crossings = sum(
                crossings[order[i]][order[j]] for i in range(n) for j in range(i + 1, n)
            )
            misaligned = sum(
                abs(i - preferred[k])
                for i, k in enumerate(order)
                if preferred[k] is not None
            )
            # A lane at position i has i lanes before it, and n - 1 - i after it
            stubs = sum(-balance[k] * i for i, k in enumerate(order))
            return n_crossings, misaligned, stubs

        if n <= 6:
            best = min(itertools.permutations(range(n)), key=cost)
            return [groups[k] for k in best]

        # Too many lanes to try all orders: swap neighbours while that improves. A
        # swap only changes the cost of the two lanes involved.
        def swap_delta(i: int, a: int, b: int) -> tuple[int, int, int]:
            """Change in cost when a (at position i) and b (at i + 1) swap."""

            def shift(k: int, old: int, new: int) -> int:
                p = preferred[k]
                return 0 if p is None else abs(new - p) - abs(old - p)

            return (
                crossings[b][a] - crossings[a][b],
                shift(a, i, i + 1) + shift(b, i + 1, i),
                balance[b] - balance[a],
            )

        order = list(range(n))
        improved = True
        while improved:
            improved = False
            for i in range(n - 1):
                if swap_delta(i, order[i], order[i + 1]) < (0, 0, 0):
                    order[i], order[i + 1] = order[i + 1], order[i]
                    improved = True
        return [groups[k] for k in order]


class VerticalDuct(Duct):
    """Duct between two components of a timeline, with vertical lanes.

    A timeline with N components has N + 1 of these (TimelineBlock.vertical_ducts):
    each component sits between its left_duct and its right_duct. Its x and y are in
    the frame of its timeline.
    """

    horizontal = False
    before = "left"
    after = "right"

    def __init__(self, timeline: "TimelineBlock") -> None:
        super().__init__(timeline)

    def calc_layout(self) -> None:
        """Set the width of this duct, self.x must be set by the TimelineBlock.

        The height is set by the TimelineBlock, once its height is known.
        """
        self.width = self.size


class HorizontalDuct(Duct):
    """Duct above a timeline, with horizontal lanes.

    It is the top_duct of the timeline below it, and the subtimeline_duct of the
    component above it: the subtimelines of one component share a single
    HorizontalDuct. Its x and y are in the frame of the timeline of that component.
    The root top duct (ModelBlock.top_duct) is in the frame of the model.
    """

    horizontal = True
    before = "up"
    after = "down"

    @property
    def minimum_height(self) -> float:
        """The minimum height needed for all lanes."""
        return self.size
