from pathlib import Path

import pytest
import ymmsl
from ymmsl.v0_2 import Configuration, Model, Operator, Reference, resolve

from ymmsl2svg.collapse import collapse_conduits

test_ymmsl_folder = Path(__file__).parent / "configurations"
configuration_files = list(test_ymmsl_folder.glob("*.ymmsl"))


def _load(path: Path) -> Model:
    configuration = ymmsl.load_as(Configuration, path)
    resolve(Reference([]), configuration)
    return configuration.root_model()


def _ports(model: Model, component: str, operator: Operator) -> list[str]:
    ports = model.components[Reference(component)].ports.values()
    return [str(port.name) for port in ports if port.operator is operator]


def _dependencies(model: Model) -> set[tuple[Reference, Reference]]:
    return {(c.sending_component(), c.receiving_component()) for c in model.conduits}


@pytest.mark.parametrize("path", configuration_files, ids=lambda path: path.name)
def test_collapse_keeps_dependencies(path: Path) -> None:
    """Every dependency between two components (or the model) is kept, every port is
    connected, and collapsing twice changes nothing more."""
    model = _load(path)
    collapsed = collapse_conduits(model)
    conduits = [str(c) for c in collapsed.conduits]
    assert _dependencies(collapsed) == _dependencies(model)
    assert len(conduits) <= len(model.conduits)
    connected = {p for c in collapsed.conduits for p in (c.sender, c.receiver)}
    assert {Reference(str(name)) for name in collapsed.ports} <= connected
    for component in collapsed.components.values():
        assert {component.name + name for name in component.ports} <= connected
    twice = collapse_conduits(collapsed)
    assert [str(c) for c in twice.conduits] == conduits


def test_evolutive_controller() -> None:
    model = _load(test_ymmsl_folder / "imas-pds-evolutive-controller.ymmsl")
    collapsed = collapse_conduits(model)
    assert len(model.conduits) == 30
    assert len(collapsed.conduits) == 15
    # One O_F port for all receivers, one F_INIT port per receiver
    assert len(_ports(collapsed, "waveform_editor", Operator.O_F)) == 1
    assert len(_ports(collapsed, "nice_evo_rd", Operator.F_INIT)) == 1
    assert len(_ports(collapsed, "torax", Operator.F_INIT)) == 1
    # Both sides of the bridge keep their own timeline
    coupler = collapsed.components[Reference("temporal_coupler")]
    timelines = {str(port.timeline) for port in coupler.ports.values()}
    assert timelines == {"a", "b"}


def test_subtimelines_stay_apart() -> None:
    """Conduits from different subtimelines of a component are not bundled, those in
    the same subtimeline are."""
    model = _load(test_ymmsl_folder / "interact-coupling.ymmsl")
    collapsed = collapse_conduits(model)
    component = "component_with_several_subtimelines"
    assert sorted(_ports(collapsed, component, Operator.O_I)) == [
        "out1__out2",
        "own_out",
        "sub_out",
    ]


def test_model_ports() -> None:
    """Model ports are merged like the ports of a component."""
    model = _load(test_ymmsl_folder / "simple-dispatch.ymmsl")
    collapsed = collapse_conduits(model)
    assert [str(name) for name in collapsed.ports] == [
        "input1__input2__input3__input4",
        "output",
    ]
    assert _ports(collapsed, "first", Operator.F_INIT) == [
        "input1__input2__input3__input4"
    ]
