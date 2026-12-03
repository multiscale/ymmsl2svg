from collections.abc import Iterable

import svg


class SvgBlock:
    """Base class for block visualizations.

    Block visualizations are a rectangle containing further elements.
    This base class creates an empty group. Derived classes are responsible for
    creating sub-components and adding those to the group.

    The layout is calculated bottom-up: a block lays out its contents around its own
    position, and the block that places it then moves it, with everything in it, to
    its final position (see translate). Once the layout is done, all coordinates are
    absolute.
    """

    def __init__(self):
        self.x: float = 0
        """X-position (top-left) of this block"""
        self.y: float = 0
        """Y-position (top-left) of this block"""
        self.width: float = 0
        """Width of this block"""
        self.height: float = 0
        """Height of this block"""

    def children(self) -> Iterable["SvgBlock"]:
        """Blocks positioned by this block, which move along with it."""
        return ()

    def translate(self, dx: float, dy: float) -> None:
        """Move this block and everything in it (see children).

        Derived classes that store other coordinates must move those too.
        """
        self.x += dx
        self.y += dy
        for child in self.children():
            child.translate(dx, dy)

    def to_svg(self) -> svg.G:
        """Create and return the SVG group to represent this object."""
        return svg.G(class_=[type(self).__name__], elements=[])
