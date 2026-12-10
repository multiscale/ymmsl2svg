from collections.abc import Callable
from typing import TYPE_CHECKING

import svg
from ymmsl.v0_2 import Conduit, Identifier, Operator, Port, Reference

from ymmsl2svg.base import SvgBlock
from ymmsl2svg.settings import settings

if TYPE_CHECKING:
    from ymmsl2svg.component_block import ComponentBlock
    from ymmsl2svg.conduit_ducts import Lane
    from ymmsl2svg.timeline_block import TimelineBlock


class PortBlock:
    """A single port of a component: its yMMSL Port, its conduits and its position."""

    _HREF = {
        Operator.F_INIT: "#port-f_init",
        Operator.O_F: "#port-o_f",
        Operator.O_I: "#port-o_i",
        Operator.S: "#port-s",
    }

    def __init__(self, group: "PortGroup", port: Port) -> None:
        self.group = group
        """Port group this port is in."""
        self.port = port
        """The yMMSL port."""
        self.conduits: list[Conduit] = []
        """Conduits connected to this port."""
        self.x: float = 0
        """x-position of the port."""
        self.y: float = 0
        """y-position of the port."""
        self.lane: Lane | None = None
        """For an O_I or S port: lane of the vertical duct of the subtimeline that its
        conduits go straight down/up to, if any (set by the ConduitRouter)."""

    @property
    def component(self) -> "ComponentBlock":
        """Component this port belongs to."""
        return self.group.component

    @property
    def name(self) -> Identifier:
        """Name of the port."""
        return self.port.name

    @property
    def operator(self) -> Operator:
        """Operator of the port."""
        return self.port.operator

    @property
    def ref(self) -> Reference:
        """Full reference to the port: component name + port name."""
        return self.component.component.name + self.port.name

    @property
    def position(self) -> tuple[float, float]:
        """(x, y) position of the port."""
        return (self.x, self.y)

    def add_conduit(self, conduit: Conduit) -> None:
        """Register a conduit connected to this port."""
        self.conduits.append(conduit)

    def to_svg(self) -> svg.Use:
        """Build the SVG representing this port."""
        return svg.Use(
            href=self._HREF[self.operator],
            x=self.x,
            y=self.y,
            elements=[svg.Title(text=str(self.name))],
        )


class VerticalPortGroup(SvgBlock):
    """The F_INIT or the O_F ports of a component, stacked on its left or right side."""

    def __init__(self, component: "ComponentBlock", operator: Operator) -> None:
        super().__init__()
        if operator not in (Operator.F_INIT, Operator.O_F):
            raise ValueError(f"A VerticalPortGroup has no {operator.name} ports")
        self.component = component
        """Component that these ports belong to."""
        self.operator = operator
        """Operator of the ports: F_INIT (left side) or O_F (right side)."""
        self._ports: list[PortBlock] = []
        """Ports, from top to bottom."""

    def add_port(self, port: Port) -> PortBlock:
        """Add a port to this group and return its PortBlock."""
        assert port.operator is self.operator
        port_block = PortBlock(self, port)
        self._ports.append(port_block)
        return port_block

    def ports(self, operator: Operator) -> list[PortBlock]:
        """Get the ports of an operator (F_INIT or O_F), from top to bottom.

        Args:
            operator: Operator of the ports, must be the operator of this group.
        """
        if operator is not self.operator:
            raise ValueError(
                f"This VerticalPortGroup has {self.operator.name} ports, not "
                f"{operator.name}"
            )
        return self._ports

    def sort_output_ports(self, key: Callable) -> None:
        """Sort O_F ports by key(conduits of the port), from bottom to top."""
        if self.operator is Operator.O_F:
            self._ports.sort(key=lambda port: key(port.conduits), reverse=True)

    def sort_input_ports(self, key: Callable) -> None:
        """Sort F_INIT ports by key(conduits of the port), from top to bottom."""
        if self.operator is Operator.F_INIT:
            self._ports.sort(key=lambda port: key(port.conduits))

    @property
    def minimum_height(self) -> float:
        """Minimum height to fit all ports."""
        return len(self._ports) * settings.port_margin

    def calc_size(self) -> None:
        """Calculate the size: as high as the component rectangle.

        The component rectangle's height must be calculated first.
        """
        self.width = settings.port_size
        self.height = self.component.component_height

    def calc_position(self, x: float, y: float) -> None:
        """Position this group and its ports, centered vertically."""
        self.x, self.y = x, y
        # Ports are drawn on the outer edge, away from the component
        x = self.x if self.operator is Operator.F_INIT else self.x + self.width
        y = self.y + self.height / 2 - (len(self._ports) - 1) * settings.port_margin / 2
        for port in self._ports:
            port.x, port.y = x, y
            y += settings.port_margin

    def to_svg(self) -> svg.G:
        """Build the SVG representing these ports."""
        group = super().to_svg()
        assert group.elements is not None
        group.elements.extend(port.to_svg() for port in self._ports)
        return group


class HorizontalPortGroup(SvgBlock):
    """The O_I and S ports of a component that send/receive in one of its subtimelines.

    A component has one of these per subtimeline, side by side below the component.
    """

    def __init__(
        self, component: "ComponentBlock", subtimeline: "TimelineBlock"
    ) -> None:
        super().__init__()
        self.component = component
        """Component that these ports belong to."""
        self.subtimeline = subtimeline
        """Subtimeline that these ports send/receive in."""
        self.o_i_ports: list[PortBlock] = []
        """O_I ports, from left to right."""
        self.s_ports: list[PortBlock] = []
        """S ports, from left to right."""

    @property
    def name(self) -> Reference:
        """Name of the component that these ports belong to."""
        return self.component.component.name

    def add_port(self, port: Port) -> PortBlock:
        """Add an O_I or S port to this group and return its PortBlock."""
        port_block = PortBlock(self, port)
        self.ports(port.operator).append(port_block)
        return port_block

    def ports(self, operator: Operator) -> list[PortBlock]:
        """Get the ports of an operator (O_I or S), from left to right.

        Args:
            operator: Operator of the ports.
        """
        if operator is Operator.O_I:
            ports = self.o_i_ports
        elif operator is Operator.S:
            ports = self.s_ports
        else:
            raise ValueError(f"A HorizontalPortGroup has no {operator.name} ports")
        return ports

    def sort_output_ports(self, key: Callable) -> None:
        """Sort the O_I ports by key(conduits of the port), from left to right."""
        self.o_i_ports.sort(key=lambda port: key(port.conduits))

    def sort_input_ports(self, key: Callable) -> None:
        """Sort the S ports by key(conduits of the port), from left to right."""
        self.s_ports.sort(key=lambda port: key(port.conduits))

    def is_connected(self) -> bool:
        """Whether one of the ports has a conduit."""
        return any(port.conduits for port in self.o_i_ports + self.s_ports)

    @property
    def minimum_height(self) -> float:
        """Minimum height to fit all ports."""
        return settings.port_size

    def calc_size(self) -> None:
        """Calculate the size: as wide as the subtimeline, and wide enough for all
        ports side by side.

        The latter matters when the subtimeline has no components: then it has no
        width, and its ports are disconnected, connected to each other, or connected
        to another (matching) timeline.

        The subtimeline's size must be calculated first.
        """
        num_ports = len(self.o_i_ports) + len(self.s_ports)
        self.width = max(self.subtimeline.width, num_ports * settings.lane_margin)
        self.height = self.minimum_height

    def calc_position(self, x: float, y: float) -> None:
        """Position this group and its ports, along its bottom edge.

        The subtimeline must be positioned first.
        """
        self.x, self.y = x, y
        port_y = self.y + self.height
        # O_I ports go from the left end of the subtimeline to the right, S ports from
        # its right end to the left. With components, the ends are its first and last
        # vertical duct, and a port whose conduits go straight down (O_I) or up (S) to
        # a vertical duct is placed above its lane in that duct. Without components,
        # the ends are those of the group: just wide enough for the ports, or with the
        # spare width of the component if they're connected (see
        # ComponentBlock.calc_size).
        components = bool(self.subtimeline.components)
        if components:
            first = self.subtimeline.vertical_ducts[0]
            last = self.subtimeline.vertical_ducts[-1]
            left, right = first.x + first.width, last.x
        else:
            left, right = self.x, self.x + self.width
        o_i_x = left + settings.lane_margin / 2
        s_x = right - settings.lane_margin / 2
        for port in self.o_i_ports:
            if components and port.lane is not None:
                port.x = port.lane.pos
            else:
                port.x, o_i_x = o_i_x, o_i_x + settings.lane_margin
            port.y = port_y
        for port in reversed(self.s_ports):
            if components and port.lane is not None:
                port.x = port.lane.pos
            else:
                port.x, s_x = s_x, s_x - settings.lane_margin
            port.y = port_y

    def to_svg(self) -> svg.G:
        """Build the SVG representing these ports."""
        group = super().to_svg()
        assert group.elements is not None
        group.elements.extend(port.to_svg() for port in self.o_i_ports + self.s_ports)
        return group


PortGroup = VerticalPortGroup | HorizontalPortGroup
"""Any group of ports of a component."""
