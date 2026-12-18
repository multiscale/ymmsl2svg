"""Tests for MUSCLE3's built-in muscle_settings_in port: conduits may connect to it
without the component declaring it, and it is drawn as the first F_INIT port."""

from pathlib import Path

import pytest
import ymmsl
from ymmsl.v0_2 import Configuration, Operator, Reference, resolve

from ymmsl2svg import ymmsl2svg
from ymmsl2svg.collapse import collapse_conduits
from ymmsl2svg.model_block import ModelBlock
from ymmsl2svg.settings import settings

MUSCLE_SETTINGS_IN = (
    Path(__file__).parent / "configurations" / "muscle-settings-in.ymmsl"
)


def test_undeclared_port_renders() -> None:
    """The port is drawn once for each of the three components with a conduit to it."""
    svg = str(ymmsl2svg(MUSCLE_SETTINGS_IN))
    assert svg.count("<title>muscle_settings_in</title>") == 3


@pytest.mark.parametrize("collapsed", [False, True], ids=["", "collapsed"])
@pytest.mark.parametrize("resequence", [False, True], ids=["", "resequenced"])
def test_drawn_first(collapsed: bool, resequence: bool, monkeypatch) -> None:
    """muscle_settings_in is the first F_INIT port, also where resequencing the ports
    would otherwise move state_in above it."""
    monkeypatch.setattr(settings, "resequence_ports", resequence)
    configuration = ymmsl.load_as(Configuration, MUSCLE_SETTINGS_IN)
    resolve(Reference([]), configuration)
    model = configuration.root_model()
    if collapsed:
        model = collapse_conduits(model)
    block = ModelBlock(model)

    def f_init_ports(component: str) -> list[str]:
        group = block.components[Reference(component)].f_init_group
        return [str(port.name) for port in group.ports(Operator.F_INIT)]

    assert f_init_ports("simulation") == ["muscle_settings_in", "state_in"]
    assert f_init_ports("analysis") == ["muscle_settings_in", "result_in"]
    assert f_init_ports("monitor") == ["muscle_settings_in"]
    assert f_init_ports("init_source") == []


def test_model_unchanged() -> None:
    """The port is only drawn: it is not added to the ports of the model."""
    configuration = ymmsl.load_as(Configuration, MUSCLE_SETTINGS_IN)
    resolve(Reference([]), configuration)
    model = configuration.root_model()
    ModelBlock(model)
    for component in model.components.values():
        assert "muscle_settings_in" not in component.ports
