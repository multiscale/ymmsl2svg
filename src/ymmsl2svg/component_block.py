from collections.abc import Callable
from typing import TYPE_CHECKING

import svg
from ymmsl.v0_2 import Component, Conduit, Identifier, Operator, Port

from ymmsl2svg.base import SvgBlock
from ymmsl2svg.conduit_ducts import VerticalDuct
from ymmsl2svg.port_groups import (
    HorizontalPortGroup,
    PortBlock,
    PortGroup,
    VerticalPortGroup,
)
from ymmsl2svg.settings import settings

if TYPE_CHECKING:
    from ymmsl2svg.timeline_block import TimelineBlock


class ComponentBlock(SvgBlock):
    """SVG Block that represents a single component in a model, including its ports."""

    def __init__(
        self,
        component: Component,
        timeline: "TimelineBlock",
        left_duct: VerticalDuct,
        right_duct: VerticalDuct,
    ) -> None:
        super().__init__()
        # Geometry
        self.component_width: float = 0
        """Width of the component rectangle"""
        self.component_height: float = 0
        """Height of the component rectangle"""

        # Data
        self.component = component
        self.timeline = timeline
        """Timeline that this component is in."""

        # Vertical ducts for conduits to the left/right of this component
        self.left_duct = left_duct
        self.right_duct = right_duct

        # Ports
        self.f_init_group = VerticalPortGroup(self, Operator.F_INIT)
        """F_INIT ports, on the left of the component."""
        self.o_f_group = VerticalPortGroup(self, Operator.O_F)
        """O_F ports, on the right of the component."""
        self.ports: dict[Identifier, PortBlock] = {}
        """All ports of this component, by name."""

        for port in component.ports.values():
            if port.operator is Operator.F_INIT:
                port_block = self.f_init_group.add_port(port)
            elif port.operator is Operator.O_F:
                port_block = self.o_f_group.add_port(port)
            else:  # O_I and S ports are added with their subtimeline
                continue
            self.ports[port.name] = port_block

        self.subtimelines: list[TimelineBlock] = []
        """Subtimelines below this component, from left to right."""
        self.o_i_s_groups: list[HorizontalPortGroup] = []
        """O_I and S ports below the component, one group per subtimeline (in the same
        order as self.subtimelines)."""

    def add_subtimeline(self, subtimeline: "TimelineBlock", ports: list[Port]) -> None:
        """Attach a subtimeline below this component, with the O_I and S ports of this
        component that send/receive in it."""
        self.subtimelines.append(subtimeline)
        subtimeline.parent = self
        group = HorizontalPortGroup(self, subtimeline)
        self.o_i_s_groups.append(group)
        for port in ports:
            self.ports[port.name] = group.add_port(port)

    @property
    def component_x(self) -> float:
        """x-position of the component rectangle"""
        return self.x + settings.port_size

    @property
    def port_groups(self) -> list[PortGroup]:
        """All port groups of this component, in drawing order."""
        return [self.f_init_group, self.o_f_group, *self.o_i_s_groups]

    def add_conduit(self, conduit: Conduit):
        """Register conduit for this component."""
        if conduit.sending_component() == self.component.name:
            portname = conduit.sending_port()
        elif conduit.receiving_component() == self.component.name:
            portname = conduit.receiving_port()
        else:
            raise RuntimeError("Unreachable")
        self.ports[portname].add_conduit(conduit)

    def cmp_ports(self, port1: Identifier, port2: Identifier) -> int:
        """Comparison function for component ports"""
        first = self.ports[port1]
        for port in first.group.ports(first.operator):
            if port.name == port1:
                return -1 if first.operator is Operator.O_F else 1
            elif port.name == port2:
                return 1 if first.operator is Operator.O_F else -1
        raise RuntimeError("Unreachable")

    def sort_output_ports(self, key: Callable) -> None:
        """Sort O_I/O_F ports in this component"""
        for group in self.port_groups:
            group.sort_output_ports(key)

    def sort_input_ports(self, key: Callable) -> None:
        """Sort F_INIT/S ports in this component"""
        for group in self.port_groups:
            group.sort_input_ports(key)

    def calc_size(self) -> None:
        """Calculate the size of this component, its ports and its subtimelines.

        The component is at least as wide as its subtimelines, so those are sized
        first. The heights of the timeline layer must be calculated first.
        """
        for subtl, group in zip(self.subtimelines, self.o_i_s_groups, strict=True):
            subtl.calc_size()
            group.calc_size()

        subtimeline_width = sum(group.width for group in self.o_i_s_groups)
        text_width = self.estimate_name_width() + 2 * settings.text_margin
        self.component_width = max(
            settings.component_width, subtimeline_width, text_width
        )
        # The connected groups of subtimelines without components share the spare
        # width, so that their ports go to the ends of the component (see
        # HorizontalPortGroup.calc_position).
        spread = [
            group
            for group in self.o_i_s_groups
            if not group.subtimeline.components and group.is_connected()
        ]
        for group in spread:
            group.width += (self.component_width - subtimeline_width) / len(spread)
        self.component_height = self.minimum_component_height
        self.f_init_group.calc_size()
        self.o_f_group.calc_size()

        # Make space for f_init and o_f ports
        self.width = self.component_width + 2 * settings.port_size

    def calc_position(self, x: float, y: float) -> None:
        """Position this component, its ports and its subtimelines.

        Args:
            x: Left edge of this component.
            y: Top of the component row of the timeline layer. The component rectangle
                is centered vertically in this row.
        """
        self.x = x
        self.y = y + (self.timeline.layer.component_height - self.component_height) // 2

        # The F_INIT and O_F ports go left and right of the component
        self.f_init_group.calc_position(self.x, self.y)
        self.o_f_group.calc_position(self.component_x + self.component_width, self.y)

        # The subtimelines go side by side, left to right, centered below the
        # component. The O_I and S ports for each subtimeline go right below the
        # component, above the subtimeline. A port group may be wider than its
        # subtimeline (when that has no components), so the groups are placed side by
        # side, each with its subtimeline at its left edge. The subtimelines are aligned
        # with the next timeline layer, so they may be lower than the bottom of the port
        # group: the conduits then extend up to the ports.
        subtimelines_width = sum(group.width for group in self.o_i_s_groups)
        x = self.component_x + (self.component_width - subtimelines_width) / 2
        subtimeline_y = (
            y
            + self.timeline.layer.component_height
            + self.timeline.layer.port_group_height
        )
        for subtl, group in zip(self.subtimelines, self.o_i_s_groups, strict=True):
            # The vertical ducts of the subtimeline must be positioned before the
            # port group, which puts its ports above their lanes.
            subtl.calc_position(x, subtimeline_y)
            group.calc_position(x, self.y + self.component_height)
            x += group.width

    @property
    def o_i_s_height(self) -> float:
        """Height of the O_I/S port groups below the component rectangle."""
        return max((g.minimum_height for g in self.o_i_s_groups), default=0)

    @property
    def minimum_component_height(self) -> float:
        """Minimum height of the component rectangle, to fit its F_INIT and O_F ports."""
        return max(
            settings.component_height,
            self.f_init_group.minimum_height,
            self.o_f_group.minimum_height,
        )

    def estimate_name_width(self) -> float:
        """Estimate the width (in pixels) of the component's name."""
        # This is intended to slightly overestimate the width (which is prettier than
        # underestimation). Note that the exact size depends on the font used by the SVG
        # viewer, so better estimates (e.g. using pillow to calculate the bounding box)
        # may still be wrong.

        # See `scripts/textsize.py` for character sizes. Assumed font size is 16px.
        # Narrow characters: (3-6 pixels) -> estimate as 5 pixels wide
        # Broad characters: (11+ pixels) -> estimate as 13 pixels wide
        # Medium characters: (8-10 pixels) -> estimate as 10 pixels wide
        lengths = {c: 5 for c in "ijlrIft.[]"} | {c: 13 for c in "BCPRUDGHNOQwmMW"}
        return sum(lengths.get(c, 10) for c in str(self.component.name))

    def to_svg(self) -> svg.G:
        """Build the SVG representing this component and its ports."""
        group = super().to_svg()
        assert group.elements is not None
        component = svg.Rect(
            x=self.component_x + settings.component_border / 2,
            y=self.y + settings.component_border / 2,
            width=self.component_width - settings.component_border,
            height=self.component_height - settings.component_border,
            class_=["component"],
            id=f"component-{self.component.name}",
        )
        text = svg.Text(
            text=str(self.component.name),
            x=self.component_x + self.component_width / 2,
            y=self.y + self.component_height / 2,
        )
        group.elements.extend([component, text])

        # Draw ports
        group.elements.extend(port_group.to_svg() for port_group in self.port_groups)

        return group
