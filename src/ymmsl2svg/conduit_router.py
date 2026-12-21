"""Routing of conduits through the ducts (see conduit_ducts).

ConduitRouter does steps 1-5, ModelBlock does step 6, and the routes are drawn in
step 7:

1. Grid: connect the ducts into a graph (DuctGrid, see conduit_duct_grid).
2. Grouping: conduits with the same sender form one ConduitGroup, drawn as one
   (branching) line, so it gets one lane per duct.
3. Path: for each conduit, find the route over the grid with the fewest bends (then
   the shortest, then through the outermost vertical ducts), from a duct next to its
   sending port to a duct next to its receiving port (_port_ducts, _find_path).
   Below a component with subtimelines, a horizontal duct is only used by conduits to
   or from that component or a component below it (_allowed, see conduit_duct_grid).
   If all model ports connect to the first or last component, their conduits go
   straight across the vertical duct in between instead (_straight_model_ports).
   The result is a ConduitRoute: one Step per duct, which records where the conduit
   enters and leaves that duct (Attachment).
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
from dataclasses import replace
from typing import TYPE_CHECKING, NamedTuple

import svg
from ymmsl.v0_2 import Conduit, Operator, Reference

from ymmsl2svg.conduit_duct_grid import (
    KEY_STEP,
    VERTICAL_DUCT_TOP,
    DuctGrid,
)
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
from ymmsl2svg._settings import settings

if TYPE_CHECKING:
    from ymmsl2svg.model_block import ModelBlock


class RouteItem(NamedTuple):
    """Item on the heap of ConduitRouter._find_path: a route that ends in a duct,
    either where it entered it (partial) or at a target (complete).

    Items compare by bends, then travel, then depth, then count.
    """

    bends: int
    """Number of times this route bends."""
    travel: int
    """Horizontal distance (in attachment keys) travelled by this route."""
    depth: int
    """Sum of the nesting depths of the vertical ducts that this route goes through.
    Among routes with as many bends and as much travel, the one through the outermost
    vertical ducts wins. Without this rule, each route would turn into the first
    vertical duct that it reaches, so two conduits going opposite ways between the
    same layers could take different vertical ducts and cross however their lanes are
    ordered. With it, they take the same one, and their lanes can nest."""
    count: int
    """Tie breaker, so ducts are never compared."""
    duct: Duct
    """Duct that this route currently ends in."""
    entry: Attachment
    """Where this route entered its current duct."""
    previous: "tuple[RouteItem, Attachment] | None"
    """Previous item and the exit from its duct, None for the first duct."""
    exit: Attachment | None = None
    """Where this route leaves its current duct at a target, None for a partial
    route."""

    def goes_through(self, duct: Duct) -> bool:
        """Whether this route goes through `duct`."""
        item = self
        while item.duct is not duct:
            if item.previous is None:
                return False
            item = item.previous[0]
        return True

    def steps(self) -> list[Step]:
        """The steps of this complete route, from start to target."""
        assert self.exit is not None
        steps = [Step(self.duct, self.entry, self.exit)]
        previous = self.previous
        while previous is not None:
            item, exit = previous
            steps.append(Step(item.duct, item.entry, exit))
            previous = item.previous
        steps.reverse()
        for first, second in itertools.pairwise(steps):
            exit, entry = first.exit, second.entry
            first.exit = _turn(exit, entry, second.exit, second.duct)
            second.entry = _turn(entry, exit, first.entry, first.duct)
        return steps


def _turn(
    attachment: Attachment, point: Attachment, other: Attachment, duct: Duct
) -> Attachment:
    """`attachment` with the side towards `other` from `point` in the next (or
    previous) duct `duct`."""
    if attachment.key == VERTICAL_DUCT_TOP:
        return attachment
    if duct.horizontal:
        side: Side = "left" if other.key < point.key else "right"
    else:
        side = "up" if other.key < point.key else "down"
    return replace(attachment, side=side)


class ConduitRouter:
    """Routes all conduits of a model over the grid of ducts (steps 1-5 in the module
    docs)."""

    def __init__(self, model_block: "ModelBlock") -> None:
        self.model_block = model_block
        self.grid = DuctGrid(model_block.timeline_block)
        """Grid of ducts that the conduits are routed over."""

        self.routes: list[ConduitRoute] = []
        self._model_port_groups: dict[Reference, ConduitGroup] = {
            port.name: conduits[0].sender
            for port in model_block.f_init_ports + model_block.o_f_ports
            if (conduits := model_block.conduits_per_port[port.name])
        }
        """Group of the conduits of each connected F_INIT or O_F model port: the sender
        of its conduits (the port itself for an F_INIT port)."""
        self._straight_model_ports = self._model_ports_at_edge_components()
        """Whether the conduits of the model ports go straight across the first or last
        vertical duct, instead of through the root top duct (see _model_port_ducts)."""

        # Find the route of each conduit through the ducts (steps 2-3), and register
        # where its group enters and leaves each duct. Lanes are assigned below, once
        # all groups passing through a duct are known.
        for conduit in model_block.model.conduits:
            steps = self._find_path(conduit)
            if not steps:
                continue  # Model S or O_I port, not supported
            group = conduit.sender
            for step in steps:
                step.duct.attach(group, step.entry)
                step.duct.attach(group, step.exit)
            self.routes.append(ConduitRoute(conduit, group, steps))

        # The order of the lanes in a horizontal duct depends on the vertical ducts
        # below it, and that of a vertical duct on the horizontal ducts that it
        # crosses (see Attachment.via). So assign lanes from the deepest layer up, and
        # in each layer first in its vertical ducts, then in its horizontal duct.
        ducts = {step.duct for route in self.routes for step in route.steps}
        self.ducts = sorted(ducts, key=self._assignment_order)
        """All ducts that conduits go through."""
        for duct in self.ducts:
            pinned = self._model_port_lanes() if duct is self._root_top_duct else {}
            LaneAssigner(duct, pinned).assign()
        self._align_ports()

    @property
    def _root_top_duct(self) -> HorizontalDuct:
        return self.model_block.top_duct

    def _model_port_lanes(self) -> dict[ConduitGroup, int]:
        """Lanes of the root top duct to pin the groups of the model ports to: the k-th
        F_INIT and the k-th O_F port of the model prefer lane k (see
        _model_port_ducts)."""
        if self._straight_model_ports:
            return {}  # The model ports don't use the root top duct
        model_block = self.model_block
        pinned: dict[ConduitGroup, int] = {}
        for ports in (model_block.f_init_ports, model_block.o_f_ports):
            connected = [p for p in ports if p.name in self._model_port_groups]
            for index, port in enumerate(connected):
                pinned.setdefault(self._model_port_groups[port.name], index)
        return pinned

    def _model_ports_at_edge_components(self) -> bool:
        """Whether all conduits of the F_INIT and O_F model ports connect to the first
        or last component of the root timeline: from an F_INIT model port to an F_INIT
        port of the first component, or from an O_F port of the last component to an
        O_F model port."""
        model_block = self.model_block
        components = model_block.timeline_block.components
        for port in model_block.f_init_ports + model_block.o_f_ports:
            f_init = port.operator is Operator.F_INIT
            for conduit in model_block.conduits_per_port[port.name]:
                partner = self._port(conduit, sending=not f_init)
                if partner is None or partner.operator is not port.operator:
                    return False
                if partner.component is not components[0 if f_init else -1]:
                    return False
        return True

    def _model_port_partner(self, name: Reference) -> PortBlock:
        """The port of the first or last component that a model port is level with
        (see _straight_model_ports): the top one, if it has more than one conduit."""
        sending = self.model_block.model.ports[name].operator is not Operator.F_INIT
        conduits = self.model_block.conduits_per_port[name]
        return min(
            (self._port(conduit, sending) for conduit in conduits),
            key=lambda port: port.group.ports(port.operator).index(port),
        )

    def _assignment_order(self, duct: Duct) -> tuple[int, bool, int]:
        """Sort key for the order of assigning lanes (see __init__): deepest first,
        vertical ducts before horizontal ducts, then from left to right."""
        return -self.grid.depth(duct), duct.horizontal, self.grid.order(duct)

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

        if port.operator in (Operator.F_INIT, Operator.O_F):
            return self._side_port_ducts(port)

        # O_I and S ports connect to the top duct of their subtimeline, or straight to
        # the first (O_I) or last (S) vertical duct of their subtimeline. In the top
        # duct, each port has a key of its own, in the order they are drawn: the O_I
        # ports right of the first vertical duct, the S ports left of the last.
        assert isinstance(port.group, HorizontalPortGroup)
        subtimeline = port.group.subtimeline
        ports = port.group.ports(port.operator)
        if port.operator is Operator.O_I:
            vertical_duct = subtimeline.vertical_ducts[0]
            key = self.grid.key(vertical_duct) + 1 + ports.index(port)
        else:
            vertical_duct = subtimeline.vertical_ducts[-1]
            key = self.grid.key(vertical_duct) - len(ports) + ports.index(port)
        return [
            (vertical_duct, Attachment(VERTICAL_DUCT_TOP, None)),
            (subtimeline.top_duct, Attachment(key, "up")),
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
        # Height relative to the middle of the component, so that the ports of the
        # components on both sides of the duct sort by height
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
            key += KEY_STEP

    def _model_port_ducts(
        self, conduit: Conduit, sending: bool
    ) -> list[tuple[Duct, Attachment]]:
        """Ducts that a conduit from or to a model port can start or end in.

        If all model ports connect to the first or last component (see
        _straight_model_ports), a model port is level with the port of that component
        it connects to, on the other side of the first (F_INIT) or last (O_F) vertical
        duct: its conduits go straight across that duct.

        Otherwise, model ports are the left (F_INIT) or right (O_F) ends of the top
        lanes of the root top duct: they are stacked in the top corners of the model,
        each at the height of its lane (see _model_port_lanes), so their conduits
        enter the duct straight.
        """
        name = conduit.sending_port() if sending else conduit.receiving_port()
        operator = self.model_block.model.ports[name].operator
        if operator not in (Operator.F_INIT, Operator.O_F):
            return []  # Model S and O_I ports are not supported
        f_init = operator is Operator.F_INIT
        if self._straight_model_ports:
            partner = self._model_port_partner(name)
            vertical_duct, attachment = self._side_port_ducts(partner)[0]
            side: Side = "left" if f_init else "right"
            return [(vertical_duct, Attachment(attachment.key, side))]
        end = self.grid.root_ends[0 if f_init else 1]
        return [(self._root_top_duct, Attachment(end, None))]

    def _allowed(
        self, duct: Duct, entry: Attachment, exit: Attachment, conduit: Conduit
    ) -> bool:
        """Whether a conduit may go through a duct from `entry` to `exit`.

        Below a component with subtimelines, a horizontal duct is only used by conduits
        from or to that component or a component below it, other conduits go over the
        component. The rest of the duct is open to all conduits (see
        DuctGrid.regions).

        Conduits that connect matching timelines may use all regions: not all components
        with matching timelines can be placed next to each other (see
        TimelineTree._group_components).
        """
        if self.model_block.timeline_tree.connects_matching_timelines(conduit):
            return True
        return all(
            conduit.sending_component() in below
            or conduit.receiving_component() in below
            for below in self.grid.passes_under(duct, entry.key, exit.key)
        )

    @staticmethod
    def _travel(duct: Duct, entry: Attachment, exit: Attachment) -> int:
        """Horizontal distance travelled through a duct."""
        return abs(exit.key - entry.key) if duct.horizontal else 0

    def _depth(self, duct: Duct) -> int:
        """Nesting depth of a vertical duct, 0 for a horizontal duct (see
        RouteItem.depth)."""
        return 0 if duct.horizontal else self.grid.depth(duct)

    def _find_path(self, conduit: Conduit) -> list[Step]:
        """Find the path of a conduit with the fewest bends (then the shortest
        horizontally, then through the outermost vertical ducts, see RouteItem) from
        one of the ducts its sending port connects to, to one of those its receiving
        port connects to (Dijkstra's algorithm).

        A path goes through each duct at most once, as its group has one lane per duct.
        Empty if the conduit is connected to a model S or O_I port (not supported).
        """
        starts = self._port_ducts(conduit, sending=True)
        targets = dict(self._port_ducts(conduit, sending=False))
        if not starts or not targets:
            return []
        counter = itertools.count()
        heap: list[RouteItem] = []
        for duct, entry in starts:
            heapq.heappush(heap, RouteItem(1, 0, 0, next(counter), duct, entry, None))
        done: set[tuple[Duct, Attachment]] = set()
        while heap:
            item = heapq.heappop(heap)
            if item.exit is not None:
                return item.steps()
            duct, entry = item.duct, item.entry
            if (duct, entry) in done:
                continue
            done.add((duct, entry))
            if duct in targets and self._allowed(duct, entry, targets[duct], conduit):
                exit = targets[duct]
                travel = item.travel + self._travel(duct, entry, exit)
                heapq.heappush(
                    heap, item._replace(travel=travel, count=next(counter), exit=exit)
                )
            for exit, neighbour, neighbour_entry in self.grid.links(duct):
                if self._allowed(duct, entry, exit, conduit) and not item.goes_through(
                    neighbour
                ):
                    heapq.heappush(
                        heap,
                        RouteItem(
                            item.bends + 1,
                            item.travel + self._travel(duct, entry, exit),
                            item.depth + self._depth(neighbour),
                            next(counter),
                            neighbour,
                            neighbour_entry,
                            (item, exit),
                        ),
                    )
        raise RuntimeError(f"Could not find a route for conduit {conduit}")

    def _align_ports(self) -> None:
        """Put O_I and S ports above the lane of the vertical duct that they connect
        straight to (see HorizontalPortGroup.calc_position)."""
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
            return port.position
        conduit = route.conduit
        name = conduit.sending_port() if sending else conduit.receiving_port()
        return self.model_port_position(name)

    def model_port_position(self, name: Reference) -> tuple[float, float]:
        """Position where conduits connect to a connected F_INIT or O_F model port:
        on the left or right edge of the model, at the height of the component port it
        is level with, or else of its lane in the root top duct (see
        _model_port_ducts)."""
        if self._straight_model_ports:
            y = self._model_port_partner(name).y
        else:
            y = self._root_top_duct.lane_of(self._model_port_groups[name]).pos
        pm = settings.port_margin
        f_init = self.model_block.model.ports[name].operator is Operator.F_INIT
        return (pm if f_init else self.model_block.width - pm), y

    def to_svg(self) -> svg.G:
        """Draw all conduits."""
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
        self, duct: Duct, pinned: dict[ConduitGroup, int] | None = None
    ) -> None:
        """Create a lane assigner for `duct`.

        Args:
            duct: Duct to assign the lanes of.
            pinned: Lane index of each group whose lane is fixed, in order of
                priority.
        """
        self.duct = duct
        self._pinned = pinned or {}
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
        crossings, and then the length of the conduits leaving the lanes sideways. Then
        groups move into the free parts of other lanes, including the pinned ones, as
        long as that doesn't add crossings (see _merge).
        """
        pinned_lanes: list[list[ConduitGroup]] = []
        for group, index in self._pinned.items():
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
        overlap with, if that doesn't add crossings (see _merge_delta). The first
        `fixed` lanes stay where they are. Groups first only move into an earlier
        lane, so that a move into a later lane can't block a better merge.
        """
        for upward in (True, False):
            merged = True
            while merged:
                merged = False
                for j in range(fixed, len(lanes)):
                    for i in range(j) if upward else range(len(lanes)):
                        if i == j or self._overlap(lanes[i], lanes[j]):
                            continue
                        if self._merge_delta(lanes, i, j) <= 0:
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

    def _merge_delta(self, lanes: list[list[ConduitGroup]], i: int, j: int) -> int:
        """Change in crossings when the groups of lane j move into lane i.

        The total number of crossings is the sum of _pair_crossings over all pairs of
        groups in different lanes, so only the pairs with a moved group change: those
        with a group in lane i end up in the same lane (no crossings any more), and
        those with a group in a lane between i and j swap order.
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
        return crossings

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

        def cost(order: tuple[int, ...] | list[int]) -> tuple[int, int]:
            n_crossings = sum(
                crossings[order[i]][order[j]] for i in range(n) for j in range(i + 1, n)
            )
            # A lane at position i has i lanes before it, and n - 1 - i after it
            stubs = sum(-balance[k] * i for i, k in enumerate(order))
            return n_crossings, stubs

        if n <= 6:
            best = min(itertools.permutations(range(n)), key=cost)
            return [groups[k] for k in best]

        # Too many lanes to try all orders: swap neighbours while that improves. A
        # swap only changes the cost of the two lanes involved.
        def swap_delta(a: int, b: int) -> tuple[int, int]:
            """Change in cost when a and b (in the next position) swap."""
            return crossings[b][a] - crossings[a][b], balance[b] - balance[a]

        order = list(range(n))
        improved = True
        while improved:
            improved = False
            for i in range(n - 1):
                if swap_delta(order[i], order[i + 1]) < (0, 0):
                    order[i], order[i + 1] = order[i + 1], order[i]
                    improved = True
        return [groups[k] for k in order]
