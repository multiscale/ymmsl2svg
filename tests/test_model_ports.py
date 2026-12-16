"""Tests for the lanes of the model ports in the root top duct, which lie beside the
components of the root timeline when they are unused above them."""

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
MODEL_PORT_LANES = test_ymmsl_folder / "model-port-lanes.ymmsl"


def load_block(source: Path | str) -> ModelBlock:
    configuration = ymmsl.load_as(Configuration, source)
    resolve(Reference([]), configuration)
    return ModelBlock(configuration.root_model())


def model_port_y(block: ModelBlock, name: str) -> float:
    return block.router.model_port_position(Reference(name))[1]


def component_top(block: ModelBlock, name: str) -> float:
    return block.components[Reference(name)].y


def test_simple_dispatch_lanes_beside() -> None:
    """The model ports only lead to the first vertical duct, so all lanes lie beside the
    components, which move up to the top of the model. The model ports stay
    stacked in the top corner."""
    block = load_block(SIMPLE_DISPATCH)
    duct = block.top_duct
    assert duct.n_model_port_lanes_beside == len(duct.lanes) == 4
    assert duct.height == 0
    assert component_top(block, "first") == component_top(block, "second") == duct.y
    heights = [model_port_y(block, f"input{i}") for i in range(1, 5)]
    assert heights == [duct.y + (i + 0.5) * settings.lane_margin for i in range(4)]


def test_lane_over_a_component_stays() -> None:
    """The lane of a conduit going over a component keeps its room above the
    components, the lane below it lies beside them."""
    block = load_block(MODEL_PORT_LANES)
    duct = block.top_duct
    assert len(duct.lanes) == 2
    assert {str(group) for group in duct.lanes[0].groups} == {"deep", "second.y"}
    assert duct.n_model_port_lanes_beside == 1
    assert component_top(block, "first") == duct.y + settings.lane_margin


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


def test_model_port_lanes_beside_go_down(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without resequencing, the lowest model port goes to the top port of the
    component: lanes only lie beside the components as far as its conduit still goes
    down."""
    monkeypatch.setattr(settings, "resequence_ports", False)
    block = load_block(SWAPPED)
    duct = block.top_duct
    assert 0 < duct.n_model_port_lanes_beside < len(duct.lanes)
    port_a = block.components[Reference("first")].ports[Reference("a")]
    assert model_port_y(block, "in4") <= port_a.y


@pytest.mark.parametrize("path", configuration_files, ids=lambda path: path.name)
def test_model_ports_do_not_overlap(path: Path) -> None:
    """On each side of the model, the ports are at least lane_margin apart."""
    block = load_block(path)
    for ports in (block.f_init_ports, block.o_f_ports):
        heights = sorted(
            block.router.model_port_position(port.name)[1]
            for port in ports
            if block.conduits_per_port[port.name]
        )
        for above, below in itertools.pairwise(heights):
            assert below - above >= settings.lane_margin


@pytest.mark.parametrize("path", configuration_files, ids=lambda path: path.name)
def test_model_port_lanes_beside_components(path: Path) -> None:
    """Conduits in model port lanes beside the components stay between the model edge
    and the vertical duct at that edge, so they don't run into a component."""
    block = load_block(path)
    duct = block.top_duct
    vertical_ducts = block.timeline_block.vertical_ducts
    left = vertical_ducts[0].x + vertical_ducts[0].width
    right = vertical_ducts[-1].x
    for route in block.router.routes:
        if any(route.group in lane.groups for lane in duct.model_port_lanes_beside):
            lane_x = [
                step.duct.lane_of(route.group).pos
                for step in route.steps
                if not step.duct.horizontal
            ]
            assert all(x <= left or x >= right for x in lane_x[:1] + lane_x[-1:])
