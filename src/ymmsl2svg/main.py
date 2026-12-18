from pathlib import Path

import svg
import ymmsl
from ymmsl.v0_2 import Configuration, Model, Operator, Port, Ports, Reference, resolve
from ymmsl.v0_2.timeline_resolver import MUSCLE_SETTINGS_IN

from ymmsl2svg.collapse import collapse_conduits
from ymmsl2svg.settings import settings
from ymmsl2svg.svg_builder import SVGBuilder


def ymmsl2svg(ymmsl_source: str | Path) -> svg.SVG:
    """Visualize a yMMSL graph as an SVG image.

    Args:
        ymmsl_source: A string containing the yMMSL data of your simulation, or
            a Path to a file containing yMMSL data.

    Returns:
        Scalable Vector Graphics image.
    """
    configuration = ymmsl.load_as(Configuration, ymmsl_source)
    return configuration2svg(configuration)


def configuration2svg(configuration: Configuration) -> svg.SVG:
    """Visualize a yMMSL graph as an SVG image.

    Args:
        configuration: A yMMSL v0.2 configuration.

    Returns:
        Scalable Vector Graphics image.
    """
    # Ensure we have a valid configuration
    resolve(Reference([]), configuration)
    configuration.check_consistent(check_runnable=False)

    # Assume a single root model for now:
    model = configuration.root_model()
    add_muscle_settings_in(model)
    if settings.collapse_conduits:
        model = collapse_conduits(model)
    builder = SVGBuilder(model)
    return builder.build_svg()


def add_muscle_settings_in(model: Model) -> None:
    """Declare MUSCLE3's built-in F_INIT port muscle_settings_in, as the first port,
    on each component that a conduit connects to it on: components have it without
    declaring it."""
    for conduit in model.conduits:
        if (
            conduit.receiving_component()
            and conduit.receiving_port() == MUSCLE_SETTINGS_IN
        ):
            component = model.components[conduit.receiving_component()]
            if MUSCLE_SETTINGS_IN not in component.ports:
                port = Port(MUSCLE_SETTINGS_IN, Operator.F_INIT)
                component.ports = Ports([port, *component.ports.values()])
