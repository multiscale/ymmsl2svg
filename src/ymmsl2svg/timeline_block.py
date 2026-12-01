from collections.abc import Callable, Iterator

import svg
from ymmsl.v0_2 import Reference

from ymmsl2svg.base import SvgBlock
from ymmsl2svg.component_block import ComponentBlock
from ymmsl2svg.conduit_ducts import HorizontalDuct, VerticalDuct
from ymmsl2svg.port_groups import HorizontalPortGroup
from ymmsl2svg.timeline_layer import TimelineLayer
from ymmsl2svg.timeline_tree import TimelineTree


class TimelineBlock(SvgBlock):
    """Container for everything inside a timeline.

    This component is responsible for the layout and ordering of all components inside a
    yMMSL timeline. Subtimelines are instantiated and layed out recursively.
    """

    def __init__(
        self, tree: TimelineTree, layer: TimelineLayer, top_duct: HorizontalDuct
    ) -> None:
        super().__init__()

        self.tree = tree
        if len(tree.parent_components) > 1:
            raise NotImplementedError(
                "Visualization for interact coupling is not yet implemented."
            )
        self.layer = layer
        layer.add(self)

        self.parent: ComponentBlock | None = None
        """Parent component of this timeline (set by ComponentBlock.add_subtimeline),
        None for the root timeline."""

        self.top_duct = top_duct
        """Horizontal duct above this timeline, shared with its sibling subtimelines
        (owned by the parent component, or the model for the root timeline)."""
        self.vertical_ducts: list[VerticalDuct] = [
            VerticalDuct(self) for _ in range(len(tree.components) + 1)
        ]
        """Vertical ducts left and right of each component."""

        self.port_group: HorizontalPortGroup | None = None
        """O_I and S ports of the parent component in this timeline (set by
        ComponentBlock.add_subtimeline), None for the root timeline."""

        # Order of components is determined by TimelineTree. Each component gets the
        # subtimelines that its O_I and S ports send/receive in. These share the
        # subtimeline duct below the component, so they are created with the component.
        self.components: list[ComponentBlock] = []
        self.subtimelines: list[TimelineBlock] = []
        for i, component in enumerate(tree.components):
            cblock = ComponentBlock(
                component, self, self.vertical_ducts[i], self.vertical_ducts[i + 1]
            )
            for subtree in tree.children.values():
                ports = subtree.parent_ports.get(component)
                if ports:
                    subtimeline = TimelineBlock(
                        subtree, layer.next_layer(), cblock.subtimeline_duct
                    )
                    self.subtimelines.append(subtimeline)
                    cblock.add_subtimeline(subtimeline, ports)
            assert len(cblock.ports) == len(component.ports)
            self.components.append(cblock)

    def _iter_vertical_ducts_and_components(
        self,
    ) -> Iterator[VerticalDuct | ComponentBlock]:
        """Iterate over all VerticalDucts and ComponentBlocks (left to right)."""
        for i, component in enumerate(self.components):
            yield self.vertical_ducts[i]
            yield component
        yield self.vertical_ducts[-1]

    def map_components(self) -> dict[Reference, ComponentBlock]:
        """Recursively map all ComponentBlocks by their component name"""
        result = {c.component.name: c for c in self.components}
        for subtl in self.subtimelines:
            result.update(subtl.map_components())
        return result

    def get_component_sort_keys(self) -> dict[Reference, tuple[int, ...]]:
        """Recursively calculate the sort key of each component (for sorting ports)."""
        result = {}
        for i, component in enumerate(self.components):
            result[component.component.name] = (i,)
            for subtimeline in component.subtimelines:
                for compname, key in subtimeline.get_component_sort_keys().items():
                    result[compname] = (i,) + key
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

    def calc_layout(self) -> None:
        """Calculate the size and layout of the timeline block and its contents."""
        width = 0
        for item in self._iter_vertical_ducts_and_components():
            item.x = width
            item.y = self.layer.top_duct_height
            if isinstance(item, ComponentBlock):
                # Center the component rectangles in the timeline layer
                item.y += (
                    self.layer.component_height - item.minimum_component_height
                ) // 2
            item.calc_layout()
            width += item.width

        self.width = width
        self.height = self.layer.height + max(
            (tl.height for tl in self.subtimelines), default=0
        )
        # The vertical ducts run from the top duct of this timeline down to its bottom
        for duct in self.vertical_ducts:
            duct.height = self.height - duct.y

    @property
    def origin(self) -> tuple[float, float]:
        """Position of this timeline in the frame of the model."""
        if self.parent is None:
            return (self.x, self.y)
        parent_x, parent_y = self.parent.timeline.origin
        return (parent_x + self.x, parent_y + self.y)

    def to_svg(self) -> svg.G:
        """Build the SVG representing this timeline.

        The contents of a timeline are laid out in its own frame, so the group is
        translated to (self.x, self.y).
        """
        group = super().to_svg()
        assert group.elements is not None
        group.transform = [svg.Translate(self.x, self.y)]
        if self.port_group is not None:
            group.elements.append(self.port_group.to_svg())
        group.elements.extend(component.to_svg() for component in self.components)
        group.elements.extend(tl.to_svg() for tl in self.subtimelines)
        return group
