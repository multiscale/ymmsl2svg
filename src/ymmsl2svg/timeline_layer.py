from typing import TYPE_CHECKING

from ymmsl2svg.conduit_ducts import HorizontalDuct

if TYPE_CHECKING:
    from ymmsl2svg.timeline_block import TimelineBlock


class TimelineLayer:
    """Group of components in the same visual "layer" (which corresponds to the
    nested-ness of the timeline of the component).
    """

    def __init__(self) -> None:
        self._next_layer: TimelineLayer | None = None
        self.timeline_blocks: list[TimelineBlock] = []
        self.duct = HorizontalDuct()
        """Horizontal duct across the whole model at the top of this layer: the top duct
        of all its timelines (see conduit_duct_grid)."""

        self.component_height: float = 0
        """Height of the tallest component rectangle in this layer."""
        self.port_group_height: float = 0
        """Height of the O_I/S port groups below the component rectangles."""

    @property
    def height(self) -> float:
        """Height of this layer: the top duct, components and O_I/S ports.

        The timelines in the next layer are placed directly below this height.
        """
        return self.duct.height + self.component_height + self.port_group_height

    @property
    def total_height(self) -> float:
        """Height of this layer and all layers below it."""
        below = self._next_layer.total_height if self._next_layer is not None else 0
        return self.height + below

    def next_layer(self) -> "TimelineLayer":
        """Get (and create as needed) the TimelineLayer below this one."""
        if self._next_layer is None:
            self._next_layer = TimelineLayer()
        return self._next_layer

    def add(self, timeline_block: "TimelineBlock") -> None:
        """Register a timeline block with this layer."""
        self.timeline_blocks.append(timeline_block)

    def calc_size(self) -> None:
        """Calculate the heights of this timeline layer and the layers below it."""
        self.duct.calc_size()
        components = [c for tlb in self.timeline_blocks for c in tlb.components]
        self.component_height = max(
            (c.minimum_component_height for c in components), default=0
        )
        self.port_group_height = max((c.o_i_s_height for c in components), default=0)

        if self._next_layer is not None:
            self._next_layer.calc_size()

    def calc_position(self, x: float, y: float, width: float) -> None:
        """Position the duct of this layer and of the layers below it.

        Args:
            x: Left edge of the duct.
            y: Top of this layer, the next layer starts at its bottom.
            width: Width of the duct, which spans the whole model.
        """
        self.duct.x, self.duct.y, self.duct.width = x, y, width
        if self._next_layer is not None:
            self._next_layer.calc_position(x, y + self.height, width)
