"""Tests for conduits between matching timelines: interact coupling and timeline
bridges."""

import itertools
from pathlib import Path

import pytest
import svg
import ymmsl
from ymmsl.v0_2 import Configuration, Operator, Reference

from ymmsl2svg.conduit_ducts import ConduitRoute, HorizontalDuct, VerticalDuct
from ymmsl2svg.model_block import ModelBlock
from ymmsl2svg.port_groups import HorizontalPortGroup, PortBlock
from ymmsl2svg.settings import settings
from ymmsl2svg.timeline_tree import build_timeline_tree

test_ymmsl_folder = Path(__file__).parent / "configurations"

INTERACT_COUPLING = test_ymmsl_folder / "interact-coupling.ymmsl"
INTERACT_NESTED = test_ymmsl_folder / "interact-nested.ymmsl"
BRIDGE = test_ymmsl_folder / "timescale-bridge.ymmsl"
NESTED_BRIDGE = test_ymmsl_folder / "timescale-bridge-nested.ymmsl"


def load_model(source: str | Path):
    return ymmsl.load_as(Configuration, source).root_model()


def port_offsets(source: Path) -> dict[str, tuple[float, float]]:
    """Per O_I and S port: its distance to the left and right end of its component."""
    block = ModelBlock(load_model(source))
    offsets = {}
    for component in block.components.values():
        left = component.component_x
        right = component.component_x + component.component_width
        for port in component.ports.values():
            if port.operator in (Operator.O_I, Operator.S):
                offsets[f"{component.component.name}.{port.name}"] = (
                    port.x - left,
                    right - port.x,
                )
    return offsets


def test_connected_ports_at_component_ends() -> None:
    """Connected ports of a subtimeline without components go to the ends of their
    component: O_I ports to the left, S ports to the right."""
    offsets = port_offsets(INTERACT_COUPLING)
    for name in ["partner.out1", "partner.out2"]:
        assert offsets[name][0] < 2 * settings.lane_margin
    for name in ["partner.in1", "partner.in2"]:
        assert offsets[name][1] < 2 * settings.lane_margin


def test_ports_divided_over_subtimelines() -> None:
    """A component with several subtimelines: the connected ones without components
    (own, to itself, and couple, to a matching timeline) share the spare width, with
    their O_I ports at their left and their S ports at their right end. The one with a
    micro model (sub) is as wide as that subtimeline, and the disconnected one (spare)
    keeps its ports side by side."""
    block = ModelBlock(load_model(INTERACT_COUPLING))
    component = block.components[Reference("component_with_several_subtimelines")]
    groups = {
        str(g.subtimeline.tree.timeline[-1]).split(".")[-1]: g
        for g in component.o_i_s_groups
    }
    assert list(groups) == ["own", "sub", "spare", "couple"]

    def spare_width(group: HorizontalPortGroup) -> float:
        ports = len(group.o_i_ports) + len(group.s_ports)
        return group.width - ports * settings.lane_margin

    assert spare_width(groups["own"]) == spare_width(groups["couple"]) > 0
    for name in ["own", "couple"]:
        group = groups[name]
        assert group.o_i_ports[0].x == group.x + settings.lane_margin / 2
        assert group.s_ports[-1].x == group.x + group.width - settings.lane_margin / 2
    assert groups["sub"].width == groups["sub"].subtimeline.width
    assert groups["spare"].width == 2 * settings.lane_margin


def ports(block: ModelBlock, route: ConduitRoute) -> tuple[PortBlock, PortBlock]:
    """The sending and receiving port of a route between two components."""
    conduit = route.conduit
    sender = block.components[conduit.sending_component()]
    receiver = block.components[conduit.receiving_component()]
    return (
        sender.ports[conduit.sending_port()],
        receiver.ports[conduit.receiving_port()],
    )


def interact_routes(block: ModelBlock) -> list[ConduitRoute]:
    """Routes of the conduits from an O_I port to an S port of another component."""
    result = []
    for route in block.router.routes:
        conduit = route.conduit
        sender_name = conduit.sending_component()
        receiver_name = conduit.receiving_component()
        if not sender_name or not receiver_name or sender_name == receiver_name:
            continue
        sender, receiver = ports(block, route)
        if sender.operator is Operator.O_I and receiver.operator is Operator.S:
            result.append(route)
    return result


INTERACT = [INTERACT_COUPLING, INTERACT_NESTED, BRIDGE, NESTED_BRIDGE]


@pytest.mark.parametrize("source", INTERACT, ids=lambda path: path.stem)
def test_port_keys_follow_drawn_order(source: Path) -> None:
    """In a horizontal duct, the attachment keys of the O_I and S ports are in the
    same order as the ports are drawn, so that the lanes are assigned with the actual
    crossings."""
    block = ModelBlock(load_model(source))
    per_duct: dict[HorizontalDuct, set[tuple[int, float]]] = {}
    for route in block.router.routes:
        if not route.conduit.sending_component():
            continue
        sender, receiver = ports(block, route)
        for port, step, attachment in [
            (sender, route.steps[0], route.steps[0].entry),
            (receiver, route.steps[-1], route.steps[-1].exit),
        ]:
            if port.operator in (Operator.O_I, Operator.S) and isinstance(
                step.duct, HorizontalDuct
            ):
                per_duct.setdefault(step.duct, set()).add((attachment.key, port.x))
    assert per_duct
    for keys_and_xs in per_duct.values():
        xs_by_key = [x for _, x in sorted(keys_and_xs)]
        assert xs_by_key == sorted(xs_by_key)


def segments(path: svg.Path) -> list[tuple[float, float, float, float]]:
    """Segments (x1, y1, x2, y2) of a drawn conduit."""
    assert path.d is not None
    points = [(command.x, command.y) for command in path.d]
    return [(*a, *b) for a, b in itertools.pairwise(points) if a != b]


def crosses(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> bool:
    """Whether a horizontal and a vertical segment cross (touching doesn't count)."""
    for h, v in [(first, second), (second, first)]:
        hx1, hy, hx2, hy2 = h
        vx, vy1, vx2, vy2 = v
        if hy != hy2 or vx != vx2:
            continue
        if min(hx1, hx2) < vx < max(hx1, hx2) and min(vy1, vy2) < hy < max(vy1, vy2):
            return True
    return False


def interact_crossings(block: ModelBlock) -> int:
    """Number of crossings between an interact conduit and any conduit of another
    group."""
    routes = block.router.routes
    paths = block.router.to_svg().elements
    assert paths is not None
    drawn = {
        id(route): segments(path) for route, path in zip(routes, paths, strict=True)
    }
    interact = {id(route) for route in interact_routes(block)}
    count = 0
    for a, b in itertools.combinations(routes, 2):
        if a.group == b.group or not ({id(a), id(b)} & interact):
            continue
        for first, second in itertools.product(drawn[id(a)], drawn[id(b)]):
            count += crosses(first, second)
    return count


MINIMAL_CROSSINGS = [
    # The two conduits of an interact coupling nest, the inner one on the upper lane,
    # so they cross neither each other nor other conduits.
    (INTERACT_COUPLING, 0),
    # A timeline bridge: the pairs nest per side.
    (BRIDGE, 0),
    (NESTED_BRIDGE, 0),
    # micro1 has other on its left and micro2 on its right. So the bracket from
    # other into the right end of micro1, and the bracket from the left end of micro1
    # to micro2, interleave: they cross once.
    (INTERACT_NESTED, 1),
]
"""Models with the fewest crossings of interact conduits that the drawing rules allow:
O_I ports at the left end and S ports at the right end of their port group."""


@pytest.mark.parametrize(
    ("source", "minimum"),
    MINIMAL_CROSSINGS,
    ids=[path.stem for path, _ in MINIMAL_CROSSINGS],
)
def test_minimal_crossings(source: Path, minimum: int) -> None:
    """Interact conduits cross other conduits no more often than necessary."""
    assert interact_crossings(ModelBlock(load_model(source))) == minimum


def test_minimal_crossings_any_conduit_order() -> None:
    """Two interact couplings between the same components: each port has a key of its
    own (see ConduitRouter._port_ducts), so the lanes nest whatever the order of the
    conduits in the model."""
    model = load_model(INTERACT_COUPLING)
    others = [c for c in model.conduits if c.sending_component() == "init"]
    interact = [c for c in model.conduits if c not in others]
    for permutation in itertools.permutations(interact[:4]):
        model.conduits = others + list(permutation) + interact[4:]
        assert interact_crossings(ModelBlock(model)) == 0


def test_filtered_conduit_between_layers() -> None:
    """With filters, an interact conduit connects ports in different layers, through a
    vertical duct between them. Both directions take the same one, the outermost."""
    block = ModelBlock(load_model(INTERACT_NESTED))
    grid = block.router.grid
    routes = [route for route in interact_routes(block) if route.conduit.filters]
    assert len(routes) == 2
    for route in routes:
        ducts = [step.duct for step in route.steps]
        assert [type(duct) for duct in ducts] == [
            HorizontalDuct,
            VerticalDuct,
            HorizontalDuct,
        ]
        assert grid.depth(ducts[0]) != grid.depth(ducts[-1])
    vertical_ducts = {route.steps[1].duct for route in routes}
    assert len(vertical_ducts) == 1
    assert grid.depth(vertical_ducts.pop()) == 0


def test_bridge_pairs_share_lanes() -> None:
    """The interact pairs on either side of a timeline bridge don't overlap, so they
    share lanes: 2 lanes for 4 conduits (see LaneAssigner._merge)."""
    block = ModelBlock(load_model(BRIDGE))
    ducts = {step.duct for route in interact_routes(block) for step in route.steps}
    assert len(ducts) == 1
    assert len(ducts.pop().lanes) == 2


def component_order(source: Path, permutation: tuple) -> dict[str, list[str]]:
    """Order of the components in each timeline, when the model lists its components
    in the order of `permutation` (of the names of its components)."""
    model = load_model(source)
    model.components = {
        Reference(name): model.components[Reference(name)] for name in permutation
    }
    result = {}
    trees = [build_timeline_tree(model)]
    while trees:
        tree = trees.pop()
        result[str(tree.timeline)] = [str(c.name) for c in tree.components]
        trees.extend(tree.children.values())
    return result


@pytest.mark.parametrize(
    ("source", "timeline", "chain"),
    [
        (BRIDGE, "", ["A", "bridge", "B"]),
        (NESTED_BRIDGE, "macro", ["micro_a", "bridge", "micro_b"]),
        (INTERACT_NESTED, "", ["other", "macro1", "macro2"]),
    ],
    ids=["bridge", "nested-bridge", "nested"],
)
def test_matching_components_are_neighbours(
    source: Path, timeline: str, chain: list[str]
) -> None:
    """Components connected through matching timelines are placed next to each other
    in this order (or reversed), however the model lists them. Cousins place their
    ancestors next to each other."""
    names = [str(name) for name in load_model(source).components]
    for permutation in itertools.permutations(names):
        order = component_order(source, permutation)[timeline]
        start = min(order.index(name) for name in chain)
        assert order[start : start + len(chain)] in (chain, chain[::-1])


TOO_MANY_MATCHES = """
ymmsl_version: v0.2
description: a timeline bridge between three components
models:
  three_bridge:
    components:
      A:
        description: A
        ports:
          o_i: output
          s: input
      B:
        description: B
        ports:
          o_i: output
          s: input
      C:
        description: C
        ports:
          o_i: output
          s: input
      bridge:
        description: timescale bridge
        ports:
          timeline A:
            o_i: a_out
            s: a_in
          timeline B:
            o_i: b_out
            s: b_in
          timeline C:
            o_i: c_out
            s: c_in
    matching_timelines:
      A: bridge.A
      B: bridge.B
      C: bridge.C
    conduits:
      A.output: bridge.a_in
      bridge.a_out: A.input
      B.output: bridge.b_in
      bridge.b_out: B.input
      C.output: bridge.c_in
      bridge.c_out: C.input
"""


def test_too_many_matching_timelines() -> None:
    """A component can be next to at most 2 others."""
    with pytest.raises(RuntimeError, match="no more than 2"):
        build_timeline_tree(load_model(TOO_MANY_MATCHES))
