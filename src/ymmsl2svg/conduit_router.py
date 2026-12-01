"""Routing of conduits through the ducts (see conduit_ducts).

ConduitRouter does steps 1-5, ModelBlock does step 6, and the routes are drawn in
step 7:

1. Grid: connect the ducts into a graph (DuctGrid, see conduit_duct_grid).
2. Grouping: conduits with the same sender form one ConduitGroup, drawn as one
   (branching) line, so it gets one lane per duct.
3. Path: for each conduit, find the route over the grid with the fewest bends, from a
   duct next to its sending port to a duct next to its receiving port (_ends,
   _find_path). A subtimeline duct is only used by conduits to or from its component
   or a component below it (_allowed). The result is a ConduitRoute: one Step per
   duct, which records where the conduit enters and leaves that duct (Attachment).
4. Lanes: once all paths are known, each duct uses the attachments of the groups
   passing through it to give each group a lane, with as few crossings as possible
   (Duct.assign_lanes). The deepest ducts go first. In the root top duct, the model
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
from dataclasses import dataclass
from typing import TYPE_CHECKING

import svg
from ymmsl.v0_2 import Conduit, Operator, Reference

from ymmsl2svg.conduit_duct_grid import VERTICAL_DUCT_TOP, DuctGrid
from ymmsl2svg.conduit_ducts import Attachment, Duct, HorizontalDuct, Side
from ymmsl2svg.port_groups import HorizontalPortGroup, PortBlock
from ymmsl2svg.settings import settings

if TYPE_CHECKING:
    from ymmsl2svg.model_block import ModelBlock

VERTICAL_DUCT_LEVEL = 2e6
"""Difference between the attachment keys in a vertical duct of the ports of components
one timeline level apart (see _side_port_ends)."""


class ConduitGroup:
    """Conduits with the same sender: usually one conduit, or several for a multicast
    in yMMSL.

    A group is drawn as one (branching) line, so it gets one lane in each duct it goes
    through. Routes refer to their group, the group itself only knows its sender.
    """

    def __init__(self, sender: Reference) -> None:
        self.sender = sender
        """Sending port of the conduits."""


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

        def move(new_x: float, new_y: float) -> None:
            # Skip zero-length moves: with square line caps they would show as a stub.
            # Merge moves in the same direction.
            nonlocal x, y
            if new_x != x:
                if isinstance(path[-1], svg.H):
                    path.pop()
                path.append(svg.H(new_x))
            if new_y != y:
                if isinstance(path[-1], svg.V):
                    path.pop()
                path.append(svg.V(new_y))
            x, y = new_x, new_y

        # Move along the lane of the previous duct to the lane of the next one
        for step in self.steps:
            pos = step.duct.lane_of(self.group).pos
            if step.duct.horizontal:
                move(x, pos)
            else:
                move(pos, y)
        if self.steps[-1].duct.horizontal:
            move(end[0], y)
        else:
            move(x, end[1])
        move(*end)
        return svg.Path(d=path, class_=["conduit"])


class ConduitRouter:
    """Routes all conduits of a model over the grid of ducts (steps 1-5 in the module
    docs)."""

    def __init__(self, model_block: "ModelBlock") -> None:
        self.model_block = model_block
        self.grid = DuctGrid(model_block.top_duct, model_block.timeline_block)
        """Grid of ducts that the conduits are routed over."""

        self.routes: list[ConduitRoute] = []
        groups: dict[Reference, ConduitGroup] = {}
        self._model_port_groups: dict[Reference, ConduitGroup] = {}
        """Group of the conduits of each connected model port."""
        for conduit in model_block.model.conduits:
            starts = self._ends(conduit, sending=True)
            targets = dict(self._ends(conduit, sending=False))
            if not starts or not targets:
                continue  # Model S or O_I port, not supported
            group = groups.setdefault(conduit.sender, ConduitGroup(conduit.sender))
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
            duct.assign_lanes(preferred, pinned)
        self._align_ports()

    @property
    def _root_top_duct(self) -> HorizontalDuct:
        return self.model_block.top_duct

    def _model_port_lanes(self) -> list[tuple[ConduitGroup, int]]:
        """Lanes of the root top duct to pin the groups of the model ports to: the k-th
        F_INIT and the k-th O_F port of the model prefer lane k (see
        _model_port_ends)."""
        pinned = []
        for operator in (Operator.F_INIT, Operator.O_F):
            for index, name in enumerate(self.model_block.stacked_ports(operator)):
                group = self._model_port_groups.get(name)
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

    def _ends(self, conduit: Conduit, sending: bool) -> list[tuple[Duct, Attachment]]:
        """Ducts (and the attachment in it) that a conduit can start or end in."""
        port = self._port(conduit, sending)
        if port is None:
            return self._model_port_ends(conduit, sending)

        component = port.component
        if port.operator in (Operator.F_INIT, Operator.O_F):
            return self._side_port_ends(port)

        # O_I and S ports connect to the subtimeline duct below the component, or
        # straight to the first (O_I) or last (S) vertical duct of their subtimeline
        assert isinstance(port.group, HorizontalPortGroup)
        subtimeline = port.group.subtimeline
        if port.operator is Operator.O_I:
            vertical_duct = subtimeline.vertical_ducts[0]
            key = self.grid.order(vertical_duct) + 0.5
        else:
            vertical_duct = subtimeline.vertical_ducts[-1]
            key = self.grid.order(vertical_duct) - 0.5
        return [
            (vertical_duct, Attachment(VERTICAL_DUCT_TOP, None)),
            (component.subtimeline_duct, Attachment(key, "up")),
        ]

    def _side_port_ends(self, port: PortBlock) -> list[tuple[Duct, Attachment]]:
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
        key = ports.index(port) - (len(ports) - 1) / 2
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

    def _model_port_ends(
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
    def _travel(duct: Duct, entry: Attachment, exit: Attachment) -> float:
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
                heapq.heappush(heap, (1, 0.0, next(counter), duct, entry, None))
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
