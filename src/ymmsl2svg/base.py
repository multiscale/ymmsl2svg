import svg


class SvgBlock:
    """Base class for block visualizations.

    Block visualizations are a rectangle containing further elements.
    This base class creates an empty group. Derived classes are responsible for
    creating sub-components and adding those to the group.

    The layout is calculated in two passes: first the sizes (width and height) of all
    blocks, bottom-up, since a block may be as large as its contents (calc_size); then
    the positions (x and y) of all blocks, top-down, since a block is placed relative
    to the block containing it (calc_position). All coordinates are absolute.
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

    def to_svg(self) -> svg.G:
        """Create and return the SVG group to represent this object."""
        return svg.G(class_=[type(self).__name__], elements=[])
