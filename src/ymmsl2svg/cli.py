import logging
import sys
from collections.abc import Callable
from dataclasses import fields
from pathlib import Path
from typing import TextIO

import click

from ymmsl2svg import ymmsl2svg
from ymmsl2svg.settings import Settings, settings

_path_type = click.Path(exists=True, path_type=Path)


def settings_options(command: Callable) -> Callable:
    """Add an option for each setting to a click command, which sets it."""
    for field in reversed(fields(Settings)):  # Reversed: list them in field order
        name = field.name.replace("_", "-")
        command = click.option(
            f"--{name}/--no-{name}" if field.type is bool else f"--{name}",
            field.name,
            type=field.type,
            default=field.default,
            show_default=True,
            expose_value=False,
            callback=lambda ctx, param, value: setattr(settings, param.name, value),
        )(command)
    return command


@click.command(no_args_is_help=True)
@click.argument("ymmsl_files", nargs=-1, required=True, type=_path_type)
@click.option("-o", "--output", type=click.File("w"), help="Output file name.")
@settings_options
@click.version_option()
def main(ymmsl_files: list[Path], output: TextIO | None):
    """Generate an SVG visualization for the provided yMMSL.

    By default the generated SVG is printed to the console output. Use the -o/--output
    option to specify an output file. The output file will be overwritten if it already
    exists!

    \b
    Arguments:
      YMMSL_FILES:  The yMMSL file containing the model you want to visualize.
    """
    logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s: %(message)s")
    if len(ymmsl_files) > 1:
        raise NotImplementedError(
            "Stacking multiple yMMSL files is not yet implemented"
        )

    svg = ymmsl2svg(ymmsl_files[0])

    if output is None:
        output = sys.stdout
    output.write(str(svg))
    output.write("\n")
