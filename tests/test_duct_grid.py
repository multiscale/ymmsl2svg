"""Tests for the grid of ducts, in particular the horizontal duct of each layer."""

from pathlib import Path

import pytest
import ymmsl
from ymmsl.v0_2 import Configuration, Reference

from ymmsl2svg.conduit_duct_grid import VERTICAL_DUCT_TOP, DuctGrid
from ymmsl2svg.conduit_ducts import HorizontalDuct, VerticalDuct
from ymmsl2svg.model_block import ModelBlock

test_ymmsl_folder = Path(__file__).parent / "configurations"
configuration_files = sorted(test_ymmsl_folder.glob("*.ymmsl"))
# Not supported yet:
configuration_files.remove(test_ymmsl_folder / "timescale-bridge.ymmsl")

SIBLINGS = """
ymmsl_version: v0.2
description: Two sibling subtimelines that both have subtimelines of their own
models:
  siblings:
    components:
      macro:
        description: macro
        ports:
          timeline branch_a:
            o_i: out_a
            s: in_a
          timeline branch_b:
            o_i: out_b
            s: in_b
      meso_a:
        description: meso_a
        ports:
          f_init: init
          o_f: final
          timeline a1:
            o_i: out
            s: in
      micro_a:
        description: micro_a
        ports:
          f_init: input
          o_f: output
      meso_b:
        description: meso_b
        ports:
          f_init: init
          o_f: final
          timeline b1:
            o_i: out
            s: in
      micro_b:
        description: micro_b
        ports:
          f_init: input
          o_f: output
      monitor:
        description: monitor
        ports:
          f_init: input
    conduits:
      macro.out_a: meso_a.init
      meso_a.final: macro.in_a
      meso_a.out: micro_a.input
      micro_a.output: meso_a.in
      macro.out_b: meso_b.init
      meso_b.final: macro.in_b
      meso_b.out: micro_b.input
      micro_b.output: [meso_b.in, last last monitor.input]
"""


def model_block(source: str | Path) -> ModelBlock:
    configuration = ymmsl.load_as(Configuration, source)
    return ModelBlock(next(iter(configuration.models.values())))


def crossing(grid: DuctGrid, layer_duct: HorizontalDuct) -> list[VerticalDuct]:
    """The vertical ducts that cross a layer duct, from left to right (not those whose
    top end it connects to, as the top duct of a timeline)."""
    return [
        neighbour
        for _, neighbour, entry in grid.links(layer_duct)
        if isinstance(neighbour, VerticalDuct) and entry.key != VERTICAL_DUCT_TOP
    ]


def check_layer_ducts(block: ModelBlock) -> None:
    """Each layer duct spans the model, is crossed by the vertical ducts above it that
    reach down to it, and is split into regions between those, from the left to the
    right of the model."""
    grid = block.router.grid
    root = block.timeline_block
    for layer_duct in grid.layer_ducts:
        assert (layer_duct.x, layer_duct.width) == (root.x, root.width)
    for layer_duct in grid.layer_ducts[1:]:
        ducts = crossing(grid, layer_duct)
        assert ducts == sorted(ducts, key=grid.key)
        assert ducts[0] is root.vertical_ducts[0]
        assert ducts[-1] is root.vertical_ducts[-1]
        for duct in ducts:
            assert duct.y < layer_duct.y
            assert layer_duct.y + layer_duct.height <= duct.y + duct.height
        regions = grid.regions(layer_duct)
        assert [left for left, _, _ in regions] == [grid.key(d) for d in ducts[:-1]]
        assert [right for _, right, _ in regions] == [grid.key(d) for d in ducts[1:]]


@pytest.mark.parametrize("path", configuration_files, ids=lambda path: path.name)
def test_layer_ducts(path: Path) -> None:
    check_layer_ducts(model_block(path))


def test_sibling_subtimelines() -> None:
    block = model_block(SIBLINGS)
    check_layer_ducts(block)
    grid = block.router.grid
    assert len(grid.layer_ducts) == 3
    components = block.components

    def region(layer_duct: HorizontalDuct, component: str) -> set[Reference]:
        """Components that may use the region of `layer_duct` below `component`."""
        left = grid.key(components[Reference(component)].left_duct)
        (below,) = [below for lo, _, below in grid.regions(layer_duct) if lo == left]
        return below

    # Open below a component with subtimelines, for it and all components below it
    everything_but_monitor = set(components) - {Reference("monitor")}
    assert region(grid.layer_ducts[1], "macro") == everything_but_monitor
    assert region(grid.layer_ducts[2], "meso_a") == {
        Reference("meso_a"),
        Reference("micro_a"),
    }
    assert region(grid.layer_ducts[2], "meso_b") == {
        Reference("meso_b"),
        Reference("micro_b"),
    }
    # Closed below a component without subtimelines
    assert region(grid.layer_ducts[1], "monitor") == set()
    assert region(grid.layer_ducts[2], "monitor") == set()
    # Closed between the sibling subtimelines branch_a and branch_b
    right_of_a = grid.key(components[Reference("meso_a")].right_duct)
    (between,) = [
        below for lo, _, below in grid.regions(grid.layer_ducts[2]) if lo == right_of_a
    ]
    assert between == set()
    # A stretch from below meso_a to below meso_b passes through three regions
    start = grid.key(components[Reference("meso_a")].left_duct) + 1
    end = grid.key(components[Reference("meso_b")].left_duct) + 1
    assert grid.passes_under(grid.layer_ducts[2], start, end) == [
        region(grid.layer_ducts[2], "meso_a"),
        set(),
        region(grid.layer_ducts[2], "meso_b"),
    ]
