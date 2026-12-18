from dataclasses import dataclass


@dataclass
class Settings:
    model_border: float = 2
    """Border width of the model."""

    component_width: float = 100
    """Minimum width of each component."""
    component_height: float = 50
    """Minimum height of each component."""
    component_border: float = 2
    """Border width of a component."""

    text_margin: float = 5
    """Approximate margin around the component name."""

    port_size: float = 7  # TODO: rescale port graphics based on this value?
    """Size of a port. N.B. adjusting this setting only affects spacing, not the actual
    size of the ports."""
    port_margin: float = 10
    """Size between the centers of two ports."""
    resequence_ports: bool = True
    """Allow resequencing ports to reduce conduit crossings. When set to False, the
    ports will be ordered as they are defined in the yMMSL file."""

    lane_margin: float = 8  # Must be >= port_size, and > conduit_width!
    """Spacing between the lanes that conduits run along (see conduit_ducts). O_I and
    S ports are spaced the same way, so they can line up with the lanes below them, and
    so are the F_INIT and O_F ports of the model, which line up with the lanes of the
    top duct."""
    port_group_gap: float = 2 * port_size
    """Minimum horizontal distance between groups of O_I and S ports."""
    subtimeline_gap: float = port_size
    """Horizontal distance between subtimelines of a component."""
    conduit_width: float = 2
    """Line width of the conduits."""

    collapse_conduits: bool = False
    """Draw one conduit per dependency between two components, instead of one per pair
    of ports: parallel conduits are bundled before the SVG is generated (see collapse)."""


# Singleton object for global settings
settings = Settings()
