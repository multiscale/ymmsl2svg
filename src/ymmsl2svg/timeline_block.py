from collections.abc import Callable

import svg
from ymmsl.v0_2 import Reference

from ymmsl2svg.base import SvgBlock
from ymmsl2svg.component_block import ComponentBlock
from ymmsl2svg.conduit_ducts import VerticalDuct
from ymmsl2svg.port_groups import HorizontalPortGroup
from ymmsl2svg.timeline_layer import TimelineLayer
from ymmsl2svg.timeline_tree import TimelineTree


class TimelineBlock(SvgBlock):
    """Container for everything inside a timeline.

    This component is responsible for the layout and ordering of all components inside a
    yMMSL timeline. Subtimelines are instantiated and layed out recursively.
    """

    def __init__(self, tree: TimelineTree, layer: TimelineLayer) -> None:
        super().__init__()

        self.tree = tree
        self.layer = layer
        layer.add(self)

        self.parent: ComponentBlock | None = None
        """Parent component of this timeline (set by ComponentBlock.add_subtimeline),
        None for the root timeline."""
        self.port_group: HorizontalPortGroup | None = None
        """O_I and S ports of the parent component that send/receive in this timeline
        (set by ComponentBlock.add_subtimeline)."""

        self.top_duct = layer.duct
        """Horizontal duct above this timeline: that of its layer, shared with all
        timelines in the layer."""
        self.vertical_ducts: list[VerticalDuct] = [
            VerticalDuct() for _ in range(max(len(tree.components), 1) + 1)
        ]
        """Vertical ducts left and right of each component. A timeline without
        components has one at each end."""

        # Order of components is determined by TimelineTree. Each component gets the
        # subtimelines that its O_I and S ports send/receive in.
        self.components: list[ComponentBlock] = []
        self.subtimelines: list[TimelineBlock] = []
        for i, component in enumerate(tree.components):
            cblock = ComponentBlock(
                component, self, self.vertical_ducts[i], self.vertical_ducts[i + 1]
            )
            for subtree in tree.children.values():
                ports = subtree.parent_ports.get(component)
                if ports:
                    subtimeline = TimelineBlock(subtree, layer.next_layer())
                    self.subtimelines.append(subtimeline)
                    cblock.add_subtimeline(subtimeline, ports)
            assert len(cblock.ports) == len(component.ports)
            self.components.append(cblock)

    def map_components(self) -> dict[Reference, ComponentBlock]:
        """Recursively map all ComponentBlocks by their component name"""
        result = {c.component.name: c for c in self.components}
        for subtl in self.subtimelines:
            result.update(subtl.map_components())
        return result

    def get_component_sort_keys(self) -> dict[Reference, tuple[int, ...]]:
        """Recursively calculate the sort key of each component (for sorting ports).

        The key of a component in a subtimeline is the key of its parent component,
        then the index of the subtimeline, then its key within the subtimeline. So the
        key of an ancestor is a prefix of the key of the component.
        """
        result = {}
        for i, component in enumerate(self.components):
            result[component.component.name] = (i,)
            for j, subtimeline in enumerate(component.subtimelines):
                for compname, key in subtimeline.get_component_sort_keys().items():
                    result[compname] = (i, j) + key
        return result

    def sort_output_ports(self, key: Callable) -> None:
        """Sort O_I/O_F ports in all components in this timeline and sub-timelines."""
        for component in self.components:
            component.sort_output_ports(key)
        for subtimeline in self.subtimelines:
            subtimeline.sort_output_ports(key)

    def sort_input_ports(self, key: Callable) -> None:
        """Sort F_INIT/S ports in all components in this timeline and sub-timelines."""
        for component in self.components:
            component.sort_input_ports(key)
        for subtimeline in self.subtimelines:
            subtimeline.sort_input_ports(key)

    def calc_size(self) -> None:
        """Calculate the width of this timeline and everything in it, at least as wide
        as its port group.

        Its height is not needed: the timeline layers determine the heights. They must
        be calculated first, and so must the size of the port group.
        """
        for component in self.components:
            component.calc_size()  # N.B. this includes the subtimelines
        self.width = self.content_width
        if self.port_group is not None:  # None for the root timeline
            self.width = max(self.width, self.port_group.width)

    @property
    def content_width(self) -> float:
        """Width of the vertical ducts and components of this timeline."""
        return sum(duct.width for duct in self.vertical_ducts) + sum(
            component.width for component in self.components
        )

    def widen(self, extra: float) -> None:
        """Make this timeline `extra` wider, to span the parent component together with
        its sibling subtimelines."""
        self.width += extra

    def calc_position(self, x: float, y: float) -> None:
        """Position this timeline and everything in it.

        The vertical ducts and components are placed alternately left to right, centred
        in the timeline, the components below the top duct (which is positioned by the
        TimelineLayer). The first and last vertical duct go at the left and right edge,
        for the port group.
        """
        self.x, self.y = x, y
        y += self.top_duct.height
        x += (self.width - self.content_width) // 2
        for duct, component in zip(self.vertical_ducts, self.components):
            duct.x = x
            x += duct.width
            component.calc_position(x, y)
            x += component.width
        first, last = self.vertical_ducts[0], self.vertical_ducts[-1]
        first.x = self.x
        last.x = self.x + self.width - last.width

    def to_svg(self) -> svg.G:
        """Build the SVG representing this timeline."""
        group = super().to_svg()
        assert group.elements is not None
        group.elements.extend(component.to_svg() for component in self.components)
        group.elements.extend(tl.to_svg() for tl in self.subtimelines)
        return group
