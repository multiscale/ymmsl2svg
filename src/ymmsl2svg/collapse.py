"""Collapse parallel conduits into one conduit per dependency.

A pre-processing step for settings.collapse_conduits: it rewrites the yMMSL model
before the SVG is generated, so the SVG generation code needs no changes. In two
steps:

1. The sending ports of each component (or of the model: its F_INIT ports) with the
   same operator and timeline are merged into one port.
2. The conduits from one merged sending port to the same component, to receiving ports
   with the same operator and timeline, and with the same filters, are bundled into one
   conduit to a merged receiving port.

Disconnected ports are removed. A new port is named after the ports it replaces,
joined with "__", so its tooltip lists them.
"""

from collections import defaultdict
from copy import copy

from ymmsl.v0_2 import (
    Conduit,
    Identifier,
    Model,
    Operator,
    Port,
    Ports,
    Reference,
    check_timelines,
)
from ymmsl.v0_2.timeline_resolver import MUSCLE_SETTINGS_IN, TimelineChecker


def collapse_conduits(model: Model) -> Model:
    """Return a copy of the model with one conduit per dependency (see module docs).

    The timelines of the result are checked when the SVG generation builds its
    timeline tree, so a collapse that breaks them fails there with yMMSL's error.
    """
    checker = check_timelines(model)

    # Groups of ports that are merged, by key: one per merged sending port (1.), and
    # one per bundle of conduits for the receiving ports (2.)
    groups: dict[tuple, list[tuple[Reference, Identifier]]] = defaultdict(list)
    bundles: dict[tuple, list[Conduit]] = defaultdict(list)
    for conduit in model.conduits:
        sender = (conduit.sending_component(), conduit.sending_port())
        receiver = (conduit.receiving_component(), conduit.receiving_port())
        sending = _group_key(model, checker, *sender)
        receiving = _group_key(model, checker, *receiver)
        groups[sending].append(sender)
        bundles[sending, receiving, tuple(conduit.filters)].append(conduit)
    for key, bundle in bundles.items():
        groups[key] = [(c.receiving_component(), c.receiving_port()) for c in bundle]

    merged: dict[Reference, Reference] = {}  # Original port -> port that replaces it
    new_ports: dict[Reference, Port] = {}
    for group in groups.values():
        component = group[0][0]
        if component and group[0][1] == MUSCLE_SETTINGS_IN:
            # MUSCLE3's built-in port is never merged (see _group_key)
            port = Port(MUSCLE_SETTINGS_IN, Operator.F_INIT)
        else:
            names = [name for _, name in group]
            port = _merged_port(_ports_of(model, component), names)
        new_ports[component + port.name] = port
        merged |= {component + name: component + port.name for _, name in group}

    conduits = [
        Conduit(str(merged[b[0].sender]), str(merged[b[0].receiver]), b[0].filters)
        for b in bundles.values()
    ]

    result = copy(model)
    result.components = {name: copy(c) for name, c in model.components.items()}
    result.conduits = conduits
    for name, owner in [(Reference([]), result), *result.components.items()]:
        # In the order of the first port each replaces, disconnected ports left out
        replacing = [merged[name + p] for p in owner.ports if name + p in merged]
        owner.ports = Ports([new_ports[port] for port in dict.fromkeys(replacing)])
    return result


def _ports_of(model: Model, component: Reference) -> Ports:
    """The ports of `component`, or of the model itself if it is empty."""
    return model.components[component].ports if component else model.ports


def _group_key(
    model: Model, checker: TimelineChecker, component: Reference, port: Identifier
) -> tuple:
    """Ports with the same key are merged: same component, operator and timeline.

    MUSCLE3's built-in muscle_settings_in port gets a key of its own: components have
    it without declaring it, so it is never merged.
    """
    if component and port == MUSCLE_SETTINGS_IN:
        return (component, port)
    operator = _ports_of(model, component)[port].operator
    return (component, operator, checker.timeline_for_port(component + port, True))


def _merged_port(ports: Ports, names: list[Identifier]) -> Port:
    """The port replacing the ports `names` out of `ports` (of one component)."""
    original = ports[names[0]]
    # Named in the order that the component declares its ports
    name = Identifier("__".join(str(port) for port in ports if port in names))
    return Port(name, original.operator, original.timeline)
