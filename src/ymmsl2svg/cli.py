import ast
import inspect
import logging
import sys
from collections.abc import Callable
from dataclasses import fields
from itertools import pairwise
from pathlib import Path
from typing import TextIO

import click
import ymmsl
from ymmsl.v0_2 import Configuration

from ymmsl2svg import configuration2svg
from ymmsl2svg.settings import Settings, settings

_path_type = click.Path(exists=True, path_type=Path)


def _field_docstrings(cls: type) -> dict[str, str]:
    """Get the docstrings of the attributes of a class, by parsing its source code."""
    body = ast.parse(inspect.getsource(cls)).body[0].body
    return {
        node.target.id: inspect.cleandoc(next_node.value.value)
        for node, next_node in pairwise(body)
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and isinstance(next_node, ast.Expr)
        and isinstance(next_node.value, ast.Constant)
        and isinstance(next_node.value.value, str)
    }


def _apply_setting(_ctx: click.Context, param: click.Parameter, value: object) -> None:
    """Click option callback to apply a setting from CLI arguments."""
    setattr(settings, param.name, value)


def model_option(command: Callable) -> Callable:
    """Add the -m/--model option to a click command."""
    return click.option(
        "-m",
        "--model",
        help="Draw the specified model, which must be present in the yMMSL files.",
    )(command)


def settings_options(command: Callable) -> Callable:
    """Add an option for each setting to a click command, which sets it."""
    docstrings = _field_docstrings(Settings)
    # Click lists the option applied last first, so apply them in reverse field order
    for field in reversed(fields(Settings)):
        name = field.name.replace("_", "-")
        command = click.option(
            f"--{name}/--no-{name}" if field.type is bool else f"--{name}",
            field.name,
            type=field.type,
            default=field.default,
            help=docstrings.get(field.name),
            show_default=True,
            expose_value=False,
            callback=_apply_setting,
        )(command)
    return command


@click.command(no_args_is_help=True)
@click.argument("ymmsl_files", nargs=-1, required=True, type=_path_type)
@click.option("-o", "--output", type=click.File("w"), help="Output file name.")
@model_option
@settings_options
@click.version_option()
def main(ymmsl_files: list[Path], output: TextIO | None, model: str | None):
    """Generate an SVG visualization for the provided yMMSL.

    By default the generated SVG is printed to the console output. Use the -o/--output
    option to specify an output file. The output file will be overwritten if it already
    exists!

    The yMMSL files are combined in the given order. Use the -m/--model option to
    choose the model to draw if there is more than one root model.

    \b
    Arguments:
      YMMSL_FILES:  The yMMSL files containing the model you want to visualize.
    """
    logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s: %(message)s")
    configuration = ymmsl.load_as(Configuration, ymmsl_files[0])
    for ymmsl_file in ymmsl_files[1:]:
        configuration.update(ymmsl.load_as(Configuration, ymmsl_file))

    svg = configuration2svg(configuration, model)

    if output is None:
        output = sys.stdout
    output.write(str(svg))
    output.write("\n")
