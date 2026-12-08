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
        self.left_overhang: float = 0
        """How far the S ports stick out beyond the left edge of the subtimeline (see
        calc_size)."""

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

    @property
    def minimum_height(self) -> float:
        """Minimum height to fit all ports."""
        return settings.port_size

    def calc_size(self) -> None:
        """Calculate the size: as wide as the subtimeline, plus room for the ports that
        stick out beyond it.

        The ports that are not above a lane go next to the first and last vertical duct
        of the subtimeline (see calc_position). When the subtimeline is too narrow for
        them, e.g. when it has no components, they stick out beyond its edges.

        The subtimeline's size and the lanes of its vertical ducts must be calculated
        first.
        """
        lane_margin = settings.lane_margin
        subtl_width = self.subtimeline.width
        first = self.subtimeline.vertical_ducts[0]
        last = self.subtimeline.vertical_ducts[-1]
        n_o_i = sum(port.lane is None for port in self.o_i_ports)
        n_s = sum(port.lane is None for port in self.s_ports)
        o_i_right = first.width + n_o_i * lane_margin
        s_left = subtl_width - last.width - n_s * lane_margin
        self.left_overhang = max(0, -s_left)
        right_overhang = max(0, o_i_right - subtl_width)
        self.width = self.left_overhang + subtl_width + right_overhang
        self.height = self.minimum_height

    def calc_position(self, x: float, y: float) -> None:
        """Position this group and its ports, along its bottom edge.

        The subtimeline must be positioned first, left_overhang to the right of x.
        """
        self.x, self.y = x, y
        port_y = self.y + self.height
        # A port whose conduits go straight down (O_I) or up (S) to a vertical duct of
        # the subtimeline is placed above its lane in that duct. The other O_I ports go
        # to the right of the first vertical duct, the other S ports to the left of the
        # last.
        first = self.subtimeline.vertical_ducts[0]
        last = self.subtimeline.vertical_ducts[-1]
        o_i_x = first.x + first.width + settings.lane_margin / 2
        s_x = last.x - settings.lane_margin / 2
        for port in self.o_i_ports:
            if port.lane is not None:
                port.x = port.lane.pos
            else:
                port.x, o_i_x = o_i_x, o_i_x + settings.lane_margin
            port.y = port_y
        for port in reversed(self.s_ports):
            if port.lane is not None:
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
