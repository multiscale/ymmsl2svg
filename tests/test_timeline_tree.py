from pathlib import Path

import pytest
import ymmsl
from ymmsl.v0_2 import Configuration, Operator, check_timelines

configuration_files = sorted((Path(__file__).parent / "configurations").glob("*.ymmsl"))


@pytest.mark.parametrize("source", configuration_files, ids=lambda path: path.name)
def test_subtimelines_named_after_their_component(source: Path) -> None:
    """yMMSL names the subtimeline of each O_I and S port after its own component, so
    a subtimeline has a single parent component. TimelineTree._ancestor_of relies on
    this. If this test fails, a newer yMMSL lets components share a subtimeline, and
    ymmsl2svg needs to support that (again)."""
    model = ymmsl.load_as(Configuration, source).root_model()
    checker = check_timelines(model)
    for component in model.components.values():
        for port in component.ports.values():
            if port.operator not in (Operator.O_I, Operator.S):
                continue
            subtimeline = checker.timeline_for_port(component.name + port.name)[-1]
            assert subtimeline[: len(component.name)] == component.name, (
                f"Subtimeline '{subtimeline}' of port '{component.name}.{port.name}' "
                "is not named after its component"
            )
