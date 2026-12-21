from pathlib import Path

import svg
import ymmsl
from ymmsl.v0_2 import Configuration, Reference, resolve

from ymmsl2svg.collapse import collapse_conduits
from ymmsl2svg._settings import settings
from ymmsl2svg.svg_builder import SVGBuilder


def ymmsl2svg(ymmsl_source: str | Path, model: str | None = None) -> svg.SVG:
    """Visualize a yMMSL graph as an SVG image.

    Args:
        ymmsl_source: A string containing the yMMSL data of your simulation, or
            a Path to a file containing yMMSL data.
        model: Name of the model to draw. Only needed when the yMMSL contains more
            than one root model (a model that is not used as an implementation).

    Returns:
        Scalable Vector Graphics image.
    """
    configuration = ymmsl.load_as(Configuration, ymmsl_source)
    return configuration2svg(configuration, model)


def configuration2svg(
    configuration: Configuration, model: str | None = None
) -> svg.SVG:
    """Visualize a yMMSL graph as an SVG image.

    Args:
        configuration: A yMMSL v0.2 configuration.
        model: Name of the model to draw. Only needed when the configuration contains
            more than one root model (a model that is not used as an implementation).

    Returns:
        Scalable Vector Graphics image.
    """
    # Ensure we have a valid configuration
    resolve(Reference([]), configuration)
    configuration.check_consistent(check_runnable=False)

    model_ref = Reference(model) if model else None
    if model_ref is not None and model_ref in configuration.models:
        model_obj = configuration.models[model_ref]
    else:
        model_obj = configuration.root_model(model_ref)
    if settings.collapse_conduits:
        model_obj = collapse_conduits(model_obj)
    builder = SVGBuilder(model_obj)
    return builder.build_svg()
