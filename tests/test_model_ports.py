"""Tests for the F_INIT and O_F ports of the model: their conduits go straight across
the first or last vertical duct when all of them connect to the first or last
component, and the disconnected ports are stacked below the connected ones."""

import itertools
from pathlib import Path

import pytest
import ymmsl
from ymmsl.v0_2 import Configuration, Reference, resolve

from ymmsl2svg.model_block import ModelBlock
from ymmsl2svg.settings import settings

test_ymmsl_folder = Path(__file__).parent / "configurations"
configuration_files = list(test_ymmsl_folder.glob("*.ymmsl"))

SIMPLE_DISPATCH = test_ymmsl_folder / "simple-dispatch.ymmsl"
MORE_FILTERS = test_ymmsl_folder / "more-filters.ymmsl"
MODEL_PORT_LANES = test_ymmsl_folder / "model-port-lanes.ymmsl"


def load_block(source: Path | str) -> ModelBlock:
    configuration = ymmsl.load_as(Configuration, source)
    resolve(Reference([]), configuration)
    return ModelBlock(configuration.root_model())


def model_port_y(block: ModelBlock, name: str) -> float:
    return block.router.model_port_position(Reference(name))[1]


def port_y(block: ModelBlock, component: str, port: str) -> float:
    return block.components[Reference(component)].ports[Reference(port)].y


def component_top(block: ModelBlock, name: str) -> float:
    return block.components[Reference(name)].y


def test_simple_dispatch_straight() -> None:
    """The model ports only connect to the first and last component, so each is level
    with its component port, and the top duct is empty."""
    block = load_block(SIMPLE_DISPATCH)
    assert not block.top_duct.lanes
    assert component_top(block, "first") == block.top_duct.y
    for i in range(1, 5):
        assert model_port_y(block, f"input{i}") == port_y(block, "first", f"input{i}")
    assert model_port_y(block, "output") == port_y(block, "second", "output")
    for route in block.router.routes:
        assert len(route.steps) == 1


def test_o_f_model_port_straight() -> None:
    """The O_F model port is level with the O_F port of the last component."""
    block = load_block(MORE_FILTERS)
    assert model_port_y(block, "final") == port_y(block, "macro", "final")


def test_model_port_to_other_component_uses_top_duct() -> None:
    """A model port connects to the second component, so all model ports use the lanes
    of the top duct, above the components."""
    block = load_block(MODEL_PORT_LANES)
    duct = block.top_duct
    assert len(duct.lanes) == 2
    assert component_top(block, "first") == duct.y + duct.size
    assert model_port_y(block, "deep") < duct.y + duct.size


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


SWAPPED = """
ymmsl_version: v0.2
models:
  swapped:
    ports:
      f_init: in1 in2 in3 in4
    components:
      first:
        description: First
        ports:
          f_init: a b c d
    conduits:
      in1: first.d
      in2: first.c
      in3: first.b
      in4: first.a
"""


def test_straight_without_resequencing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without resequencing, each model port is still level with its own port."""
    monkeypatch.setattr(settings, "resequence_ports", False)
    block = load_block(SWAPPED)
    for model_port, port in zip(["in1", "in2", "in3", "in4"], "dcba", strict=True):
        assert model_port_y(block, model_port) == port_y(block, "first", port)


@pytest.mark.parametrize("path", configuration_files, ids=lambda path: path.name)
def test_model_ports_do_not_overlap(path: Path) -> None:
    """On each side of the model, the ports are at least lane_margin apart."""
    block = load_block(path)
    for ports in (block.f_init_ports, block.o_f_ports):
        heights = sorted(block._port_heights(ports).values())
        for above, below in itertools.pairwise(heights):
            assert below - above >= settings.lane_margin


@pytest.mark.parametrize("path", configuration_files, ids=lambda path: path.name)
def test_disconnected_ports_stacked_per_side(path: Path) -> None:
    """On each side of the model, the disconnected ports are stacked directly below
    the lowest connected port on that side, or from the top if there is none."""
    block = load_block(path)
    for ports in (block.f_init_ports, block.o_f_ports):
        heights = block._port_heights(ports)
        connected = [p for p in ports if block.conduits_per_port[p.name]]
        disconnected = [p for p in ports if not block.conduits_per_port[p.name]]
        y = max(
            (heights[p.name] for p in connected),
            default=block.top_duct.y - settings.lane_margin / 2,
        )
        for port in disconnected:
            y += settings.lane_margin
            assert heights[port.name] == y


def test_disconnected_port_below_own_side() -> None:
    """The right side has one connected port, the left side two: the disconnected O_F
    port goes directly below the connected O_F port, not below all lanes."""
    block = load_block(MODEL_PORT_LANES)
    heights = block._port_heights(block.o_f_ports)
    assert heights[Reference("unused_out")] == heights[Reference("out")] + (
        settings.lane_margin
    )
