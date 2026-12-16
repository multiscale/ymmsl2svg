"""Tests for the F_INIT and O_F ports of the model: their conduits go straight across
the first or last vertical duct when all of them connect to the first or last
component, and the disconnected ports are stacked below the connected ones."""

from pathlib import Path

import ymmsl
from ymmsl.v0_2 import Configuration, Reference, resolve

from ymmsl2svg.model_block import ModelBlock
from ymmsl2svg.settings import settings

test_ymmsl_folder = Path(__file__).parent / "configurations"
SIMPLE_DISPATCH = test_ymmsl_folder / "simple-dispatch.ymmsl"
MODEL_PORT_LANES = test_ymmsl_folder / "model-port-lanes.ymmsl"


def load_block(source: Path | str) -> ModelBlock:
    configuration = ymmsl.load_as(Configuration, source)
    resolve(Reference([]), configuration)
    return ModelBlock(configuration.root_model())


def model_port_y(block: ModelBlock, name: str) -> float:
    return block.router.model_port_position(Reference(name))[1]


def port_y(block: ModelBlock, component: str, port: str) -> float:
    return block.components[Reference(component)].ports[Reference(port)].y


def test_straight_to_first_and_last_component() -> None:
    """The model ports only connect to the first and last component, so each is level
    with its component port, and the top duct is empty."""
    block = load_block(SIMPLE_DISPATCH)
    assert not block.top_duct.lanes
    for i in range(1, 5):
        assert model_port_y(block, f"input{i}") == port_y(block, "first", f"input{i}")
    assert model_port_y(block, "output") == port_y(block, "second", "output")


def test_other_component_uses_top_duct() -> None:
    """A model port connects to the second component, so the model ports use the lanes
    of the top duct, above the components."""
    block = load_block(MODEL_PORT_LANES)
    duct = block.top_duct
    assert len(duct.lanes) == 2
    below_lanes = duct.y + duct.size
    assert model_port_y(block, "deep") < below_lanes <= port_y(block, "first", "a")


FAN_OUT = """
ymmsl_version: v0.2
models:
  fan_out:
    ports:
      f_init: in
    components:
      first:
        description: First
        ports:
          f_init: a b
    conduits:
      in: [first.a, first.b]
"""


def test_fan_out_level_with_top_port() -> None:
    """A model port with two conduits is level with the top one of its ports."""
    block = load_block(FAN_OUT)
    top = min(port_y(block, "first", "a"), port_y(block, "first", "b"))
    assert model_port_y(block, "in") == top


def test_disconnected_port_below_own_side() -> None:
    """The disconnected O_F port goes directly below the one connected O_F port, not
    below the lowest port on the other side."""
    block = load_block(MODEL_PORT_LANES)
    heights = block._port_heights(block.o_f_ports)
    out, unused_out = heights[Reference("out")], heights[Reference("unused_out")]
    assert unused_out == out + settings.lane_margin
