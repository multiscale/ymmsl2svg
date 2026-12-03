"""Routing of conduits through the ducts (see conduit_ducts).

ConduitRouter does steps 1-5, ModelBlock does step 6, and the routes are drawn in
step 7:

1. Grid: connect the ducts into a graph (DuctGrid, see conduit_duct_grid).
2. Grouping: conduits with the same sender form one ConduitGroup, drawn as one
   (branching) line, so it gets one lane per duct.
3. Path: for each conduit, find the route over the grid with the fewest bends, from a
   duct next to its sending port to a duct next to its receiving port (_port_ducts,
   _find_path). A subtimeline duct is only used by conduits to or from its component
   or a component below it (_allowed). The result is a ConduitRoute: one Step per
   duct, which records where the conduit enters and leaves that duct (Attachment).
4. Lanes: once all paths are known, each duct uses the attachments of the groups
   passing through it to give each group a lane, with as few crossings as possible
   (LaneAssigner). The deepest ducts go first. In the root top duct, the model
   ports go first.
5. Port alignment: O_I and S ports move above the lane their conduit drops into
   (_align_ports).
6. Layout (ModelBlock.calc_layout): ducts get their size from their number of lanes,
   and the components are placed around them.
7. Drawing: each route alternates between the x of a vertical lane and the y of a
   horizontal lane, and only bends between ducts (ConduitRoute.to_svg).
"""

import heapq
import itertools
from typing import TYPE_CHECKING

import svg
from ymmsl.v0_2 import Conduit, Operator, Reference

from ymmsl2svg.conduit_duct_grid import VERTICAL_DUCT_TOP, DuctGrid
from ymmsl2svg.conduit_ducts import (
    Attachment,
    ConduitGroup,
    ConduitRoute,
    Duct,
    HorizontalDuct,
    Side,
    Step,
)
from ymmsl2svg.port_groups import HorizontalPortGroup, PortBlock
from ymmsl2svg.settings import settings

if TYPE_CHECKING:
    from ymmsl2svg.model_block import ModelBlock

VERTICAL_DUCT_LEVEL = 2 * 10**6
"""Difference between the attachment keys in a vertical duct of the ports of components
one timeline level apart (see _side_port_ducts)."""


class ConduitRouter:
    """Routes all conduits of a model over the grid of ducts (steps 1-5 in the module
    docs)."""

    def __init__(self, model_block: "ModelBlock") -> None:
        self.model_block = model_block
        self.grid = DuctGrid(model_block.top_duct, model_block.timeline_block)
        """Grid of ducts that the conduits are routed over."""

        self.routes: list[ConduitRoute] = []
        self._model_port_groups: dict[Reference, ConduitGroup] = {}
        """Group of the conduits of each connected model port."""

        # Find the route of each conduit through the ducts (steps 2-3), and register
        # where its group enters and leaves each duct. Lanes are assigned below, once
        # all groups passing through a duct are known.
        for conduit in model_block.model.conduits:
            starts = self._port_ducts(conduit, sending=True)
            targets = dict(self._port_ducts(conduit, sending=False))
            if not starts or not targets:
                continue  # Model S or O_I port, not supported
            group = conduit.sender
            for sending in (True, False):
                if self._port(conduit, sending) is None:
                    name = (
                        conduit.sending_port() if sending else conduit.receiving_port()
                    )
                    self._model_port_groups.setdefault(name, group)
            steps = self._find_path(conduit, starts, targets)
            for step in steps:
                step.duct.attach(group, step.entry)
                step.duct.attach(group, step.exit)
            self.routes.append(ConduitRoute(conduit, group, steps))

        # The order of the lanes in a horizontal duct depends on the vertical ducts
        # below it, and that of a vertical duct on the subtimeline ducts of its
        # neighbouring components (see Attachment.via). So assign lanes from the
        # deepest timelines up, and for each timeline first in its vertical ducts,
        # then in its top duct.
        # Horizontal ducts at the same depth are assigned from left to right, so a
        # group crossing a vertical duct from one horizontal duct into the next can
        # prefer the lane it has in the first.
        ducts = {step.duct for route in self.routes for step in route.steps}
        self.ducts = sorted(ducts, key=self._assignment_order)
        """All ducts that conduits go through."""
        neighbours = self._neighbouring_horizontal_ducts()
        for duct in self.ducts:
            preferred = {
                group: other.lane_of(group).index
                for group, other in neighbours.get(duct, [])
                if other.lanes
            }
            pinned = self._model_port_lanes() if duct is self._root_top_duct else []
            LaneAssigner(duct, preferred, pinned).assign()
        self._align_ports()

    @property
    def _root_top_duct(self) -> HorizontalDuct:
        return self.model_block.top_duct

    def _model_port_lanes(self) -> list[tuple[ConduitGroup, int]]:
        """Lanes of the root top duct to pin the groups of the model ports to: the k-th
        F_INIT and the k-th O_F port of the model prefer lane k (see
        _model_port_ducts)."""
        model_block = self.model_block
        pinned = []
        for ports in (model_block.f_init_ports, model_block.o_f_ports):
            connected = [p for p in ports if model_block.conduits_per_port[p.name]]
            for index, port in enumerate(connected):
                group = self._model_port_groups.get(port.name)
                if group is not None and group not in {n for n, _ in pinned}:
                    pinned.append((group, index))
        return pinned

    def _assignment_order(self, duct: Duct) -> tuple[int, bool, int]:
        """Sort key for the order of assigning lanes (see __init__): deepest first,
        vertical ducts before horizontal ducts, then from left to right."""
        return -self.grid.depth(duct), duct.horizontal, self.grid.order(duct)

    def _neighbouring_horizontal_ducts(
        self,
    ) -> dict[Duct, list[tuple[ConduitGroup, Duct]]]:
        """Per horizontal duct: the groups that cross a vertical duct into another
        horizontal duct at the same depth, and that other horizontal duct."""
        neighbours: dict[Duct, list[tuple[ConduitGroup, Duct]]] = {}
        for route in self.routes:
            for a, _, c in zip(route.steps, route.steps[1:], route.steps[2:]):
                if (
                    a.duct.horizontal
                    and c.duct.horizontal
                    and self.grid.depth(a.duct) == self.grid.depth(c.duct)
                ):
                    neighbours.setdefault(a.duct, []).append((route.group, c.duct))
                    neighbours.setdefault(c.duct, []).append((route.group, a.duct))
        return neighbours

    def _port(self, conduit: Conduit, sending: bool) -> PortBlock | None:
        """The sending or receiving port of a conduit, None for a model port."""
        if sending:
            component, port = conduit.sending_component(), conduit.sending_port()
        else:
            component, port = conduit.receiving_component(), conduit.receiving_port()
        if not component:
            return None
        return self.model_block.components[component].ports[port]

    def _port_ducts(
        self, conduit: Conduit, sending: bool
    ) -> list[tuple[Duct, Attachment]]:
        """Ducts (and the attachment in each) that the sending or receiving port of a
        conduit connects to."""
        port = self._port(conduit, sending)
        if port is None:
            return self._model_port_ducts(conduit, sending)

        component = port.component
        if port.operator in (Operator.F_INIT, Operator.O_F):
            return self._side_port_ducts(port)

        # O_I and S ports connect to the subtimeline duct below the component, or
        # straight to the first (O_I) or last (S) vertical duct of their subtimeline
        assert isinstance(port.group, HorizontalPortGroup)
        subtimeline = port.group.subtimeline
        if port.operator is Operator.O_I:
            vertical_duct = subtimeline.vertical_ducts[0]
            key = self.grid.key(vertical_duct) + 1
        else:
            vertical_duct = subtimeline.vertical_ducts[-1]
            key = self.grid.key(vertical_duct) - 1
        return [
            (vertical_duct, Attachment(VERTICAL_DUCT_TOP, None)),
            (component.subtimeline_duct, Attachment(key, "up")),
        ]

    def _side_port_ducts(self, port: PortBlock) -> list[tuple[Duct, Attachment]]:
        """Vertical ducts that an F_INIT or O_F port connects to.

        That is the vertical duct next to the port. If the component is the first
        (F_INIT) or last (O_F) one of its timeline, and that timeline is the first or
        last subtimeline of its parent component, nothing is in between the port and
        the vertical duct next to the parent component either: the port also connects
        straight across to that duct, at the height of the port. And so on, up the
        timelines.
        """
        f_init = port.operator is Operator.F_INIT
        side: Side = "right" if f_init else "left"
        ports = port.group.ports(port.operator)
        # Centred around 0, in steps of 2 so the keys are integers
        key = 2 * ports.index(port) - (len(ports) - 1)
        component = port.component
        ends: list[tuple[Duct, Attachment]] = []
        while True:
            vertical_duct = component.left_duct if f_init else component.right_duct
            ends.append((vertical_duct, Attachment(key, side)))
            timeline, parent = component.timeline, component.timeline.parent
            if parent is None:
                return ends
            first_or_last = 0 if f_init else -1
            if (
                timeline.components[first_or_last] is not component
                or parent.subtimelines[first_or_last] is not timeline
            ):
                return ends
            # The port is one timeline level deeper relative to the parent's duct
            component = parent
            key += VERTICAL_DUCT_LEVEL

    def _model_port_ducts(
        self, conduit: Conduit, sending: bool
    ) -> list[tuple[Duct, Attachment]]:
        """Ducts that a conduit from or to a model port can start or end in.

        Model ports are the left (F_INIT) or right (O_F) ends of the top lanes of the
        root top duct: they are stacked in the top corners of the model, each at the
        height of its lane (see _model_port_lanes), so their conduits enter the duct
        straight.
        """
        name = conduit.sending_port() if sending else conduit.receiving_port()
        operator = self.model_block.model.ports[name].operator
        if operator not in (Operator.F_INIT, Operator.O_F):
            return []  # Model S and O_I ports are not supported
        end = self.grid.root_ends[0 if operator is Operator.F_INIT else 1]
        return [(self._root_top_duct, Attachment(end, None))]

    def _allowed(self, duct: Duct, conduit: Conduit) -> bool:
        """Whether a conduit may use a duct.

        The subtimeline duct below a component is only used by conduits from or to
        that component or a component below it, other conduits go over the component.
        """
        below = self.grid.components_below(duct)
        if below is None:
            return True
        return (
            conduit.sending_component() in below
            or conduit.receiving_component() in below
        )

    @staticmethod
    def _travel(duct: Duct, entry: Attachment, exit: Attachment) -> int:
        """Horizontal distance travelled through a duct."""
        return abs(exit.key - entry.key) if duct.horizontal else 0

    def _find_path(
        self,
        conduit: Conduit,
        starts: list[tuple[Duct, Attachment]],
        targets: dict[Duct, Attachment],
    ) -> list[Step]:
        """Find the path with the fewest bends (then the shortest horizontally) from
        one of the `starts` to one of the `targets` (Dijkstra's algorithm)."""
        counter = itertools.count()  # Tie breaker, so ducts are never compared
        # Heap items: (bends, travel, counter, duct, entry, previous). previous is
        # (previous item, exit from its duct). duct is None for a complete path.
        heap: list = []
        for duct, entry in starts:
            if self._allowed(duct, conduit):
                heapq.heappush(heap, (1, 0, next(counter), duct, entry, None))
        done: set[tuple[Duct, Attachment]] = set()
        while heap:
            item = heapq.heappop(heap)
            bends, travel, _, duct, entry, _ = item
            if duct is None:
                return self._unwind(item)
            if (duct, entry) in done:
                continue
            done.add((duct, entry))
            if duct in targets:
                exit = targets[duct]
                travel_end = travel + self._travel(duct, entry, exit)
                heapq.heappush(
                    heap, (bends, travel_end, next(counter), None, None, (item, exit))
                )
            for exit, neighbour, neighbour_entry in self.grid.links(duct):
                if self._allowed(neighbour, conduit):
                    heapq.heappush(
                        heap,
                        (
                            bends + 1,
                            travel + self._travel(duct, entry, exit),
                            next(counter),
                            neighbour,
                            neighbour_entry,
                            (item, exit),
                        ),
                    )
        raise RuntimeError(f"Could not find a route for conduit {conduit}")

    @staticmethod
    def _unwind(item: tuple) -> list[Step]:
        """Get the steps of a complete path found by _find_path."""
        steps = []
        previous = item[5]
        while previous is not None:
            item, exit = previous
            steps.append(Step(item[3], item[4], exit))
            previous = item[5]
        return steps[::-1]

    def _align_ports(self) -> None:
        """Put O_I and S ports above the lane of the vertical duct that they connect
        straight to (see HorizontalPortGroup.calc_layout)."""
        for route in self.routes:
            for sending, step in [(True, route.steps[0]), (False, route.steps[-1])]:
                port = self._port(route.conduit, sending)
                if (
                    port is not None
                    and port.operator in (Operator.O_I, Operator.S)
                    and not step.duct.horizontal
                ):
                    port.lane = step.duct.lane_of(route.group)

    def _endpoint(self, route: ConduitRoute, sending: bool) -> tuple[float, float]:
        """Position of the sending or receiving port of a route."""
        port = self._port(route.conduit, sending)
        if port is not None:
            return port.absolute_position
        conduit = route.conduit
        name = conduit.sending_port() if sending else conduit.receiving_port()
        return self.model_port_position(name)

    def model_port_position(self, name: Reference) -> tuple[float, float]:
        """Position where conduits connect to a connected F_INIT or O_F model port:
        on the left or right edge of the model, at the height of its lane in the root
        top duct."""
        y = self._root_top_duct.lane_of(self._model_port_groups[name]).pos
        pm = settings.port_margin
        f_init = self.model_block.model.ports[name].operator is Operator.F_INIT
        return (pm if f_init else self.model_block.width - pm), y

    def to_svg(self) -> svg.G:
        """Draw all conduits, in the frame of the model."""
        return svg.G(
            class_=["conduits"],
            elements=[
                route.to_svg(self._endpoint(route, True), self._endpoint(route, False))
                for route in self.routes
            ],
        )


class LaneAssigner:
    """Assigns the lanes of one duct, from the attachments of the conduit groups that
    pass through it (step 4 in the module docs)."""

    def __init__(
        self,
        duct: Duct,
        preferred: dict[ConduitGroup, int] | None = None,
        pinned: list[tuple[ConduitGroup, int]] | None = None,
    ) -> None:
        """Create a lane assigner for `duct`.

        Args:
            duct: Duct to assign the lanes of.
            preferred: Preferred lane index per group, for groups that continue in
                another duct at the same height: they go straight if their index is the
                same.
            pinned: (group, lane index) for groups whose lane is fixed, in order of
                priority.
        """
        self.duct = duct
        self._preferred = preferred or {}
        """Preferred lane index per group, see assign."""
        self._pinned = pinned or []
        """Groups whose lane is fixed, see assign."""
        self._spans: dict[ConduitGroup, tuple[tuple[int, int], tuple[int, int]]] = {}
        """Cache for _span."""
        self._pair_crossings: dict[tuple[ConduitGroup, ConduitGroup], int] = {}
        """Crossings per pair of groups, see _calc_pair_crossings."""

    def assign(self) -> None:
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
        """
        pinned_lanes: list[list[ConduitGroup]] = []
        for group, index in self._pinned:
            while index < len(pinned_lanes) and self._overlap(
                pinned_lanes[index], [group]
            ):
                index += 1
            while len(pinned_lanes) <= index:
                pinned_lanes.append([])
            pinned_lanes[index].append(group)
        pinned_groups = {group for lane in pinned_lanes for group in lane}
        self._pair_crossings = self._calc_pair_crossings(list(self.duct.attachments))

        others = sorted(set(self.duct.attachments) - pinned_groups, key=self._span)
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
        self.duct.set_lanes(lanes)

    def _key(self, group: ConduitGroup, attachment: Attachment) -> tuple[int, int]:
        """Order of an attachment of a group, refined by its lane in attachment.via
        (after the attachments without via at the same key)."""
        if attachment.via is None:
            return attachment.key, 0
        return attachment.key, attachment.via.lane_of(group).index + 1

    def _span(self, group: ConduitGroup) -> tuple[tuple[int, int], tuple[int, int]]:
        """First and last attachment of a group along the duct (cached while assigning
        lanes, as the lanes of attachment.via don't change by then)."""
        span = self._spans.get(group)
        if span is None:
            keys = [self._key(group, a) for a in self.duct.attachments[group]]
            span = self._spans[group] = (min(keys), max(keys))
        return span

    def _merge(
        self, lanes: list[list[ConduitGroup]], fixed: int
    ) -> list[list[ConduitGroup]]:
        """Move groups into other lanes where they fit, to use fewer lanes.

        The groups of a lane move into the first lane (from the start) that they don't
        overlap with, if that doesn't add crossings or move groups away from their
        preferred lane (see _merge_delta). The first `fixed` lanes stay where they are.
        """
        merged = True
        while merged:
            merged = False
            for j in range(fixed, len(lanes)):
                for i in range(len(lanes)):
                    if i == j or self._overlap(lanes[i], lanes[j]):
                        continue
                    if self._merge_delta(lanes, i, j) <= (0, 0):
                        lanes = [
                            lane + lanes[j] if k == i else lane
                            for k, lane in enumerate(lanes)
                            if k != j
                        ]
                        merged = True
                        break
                if merged:
                    break
        return lanes

    def _merge_delta(
        self, lanes: list[list[ConduitGroup]], i: int, j: int
    ) -> tuple[int, int]:
        """Change in (crossings, misaligned) when the groups of lane j move into lane i.

        The total number of crossings is the sum of _pair_crossings over all pairs of
        groups in different lanes, so only the pairs with a moved group change: those
        with a group in lane i end up in the same lane (no crossings any more), and
        those with a group in a lane between i and j swap order. The misalignment only
        changes for the moved groups, and for the groups in the lanes after j, which
        move up by one.
        """
        pairs = self._pair_crossings
        crossings = 0
        for b in lanes[j]:
            for a in lanes[i]:
                crossings -= pairs[a, b] if i < j else pairs[b, a]
            for k in range(min(i, j) + 1, max(i, j)):
                for a in lanes[k]:
                    if i < j:
                        crossings += pairs[b, a] - pairs[a, b]
                    else:
                        crossings += pairs[a, b] - pairs[b, a]

        def shift(group: ConduitGroup, old: int, new: int) -> int:
            p = self._preferred.get(group)
            return 0 if p is None else abs(new - p) - abs(old - p)

        new_index = i if i < j else i - 1
        misaligned = sum(shift(group, j, new_index) for group in lanes[j])
        misaligned += sum(
            shift(group, k, k - 1)
            for k in range(j + 1, len(lanes))
            for group in lanes[k]
        )
        return crossings, misaligned

    def _overlap(self, first: list[ConduitGroup], second: list[ConduitGroup]) -> bool:
        """Whether any group of `first` overlaps with any group of `second`."""
        for a, b in itertools.product(first, second):
            lo_a, hi_a = self._span(a)
            lo_b, hi_b = self._span(b)
            if lo_a <= hi_b and lo_b <= hi_a:
                return True
        return False

    def _calc_pair_crossings(
        self, groups: list[ConduitGroup]
    ) -> dict[tuple[ConduitGroup, ConduitGroup], int]:
        """Number of crossings between each pair of groups (a, b), when the lane of a is
        before the lane of b.

        A conduit leaving b to the `before` side crosses a, if a is occupied at that
        point (and vice versa). Conduits that touch count as crossing. The crossings
        between two lanes are the sum over the pairs of their groups, which is what
        _merge_delta relies on.
        """
        before, after = self.duct.before, self.duct.after
        keys = {
            group: [(self._key(group, a), a.side) for a in self.duct.attachments[group]]
            for group in groups
        }
        pairs = {}
        for a, b in itertools.permutations(groups, 2):
            lo_a, hi_a = self._span(a)
            lo_b, hi_b = self._span(b)
            pairs[a, b] = sum(
                1 for key, side in keys[b] if side == before and lo_a <= key <= hi_a
            ) + sum(1 for key, side in keys[a] if side == after and lo_b <= key <= hi_b)
        return pairs

    def _stub_balance(self, group: ConduitGroup) -> int:
        """How much a group wants to be at the end rather than at the start: the number
        of conduits leaving it to the `after` side minus those leaving to `before`."""
        sides = [attachment.side for attachment in self.duct.attachments[group]]
        return sides.count(self.duct.after) - sides.count(self.duct.before)

    def _order(self, groups: list[ConduitGroup]) -> list[ConduitGroup]:
        """Order of groups (each on its own lane) with the lowest cost, see assign."""
        n = len(groups)
        crossings = [
            [self._pair_crossings[a, b] if a != b else 0 for b in groups]
            for a in groups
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
