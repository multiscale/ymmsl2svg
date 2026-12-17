"""Collapse parallel conduits into one conduit per dependency.

A pre-processing step for settings.collapse_conduits: it rewrites the yMMSL model
before the layout, which itself is unchanged. Conduits between the same two
components, ports with the same operators and timelines, and the same filters are
bundled into one conduit between two new ports. A new port is named after the ports
it replaces, joined with "__", so its tooltip lists them.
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


def collapse_conduits(model: Model) -> Model:
    """Return a copy of the model with one conduit per dependency (see module docs).

    Conduits to or from model ports are kept as they are: the model ports are the
    interface of the model.

    The timelines of the result are checked when the layout builds its timeline tree,
    so a collapse that breaks them fails there with yMMSL's error.
    """
    checker = check_timelines(model)

    def operator(component: Reference, port: Identifier) -> Operator:
        return model.components[component].ports[port].operator

    bundles: dict[tuple, list[Conduit]] = defaultdict(list)
    for conduit in model.conduits:
        if not conduit.sending_component() or not conduit.receiving_component():
            key: tuple = (conduit.sender, conduit.receiver)  # Model port: on its own
        else:
            key = (
                conduit.sending_component(),
                operator(conduit.sending_component(), conduit.sending_port()),
                checker.timeline_for_port(conduit.sender, True),
                conduit.receiving_component(),
                operator(conduit.receiving_component(), conduit.receiving_port()),
                checker.timeline_for_port(conduit.receiver, True),
                tuple(conduit.filters),
            )
        bundles[key].append(conduit)

    new_ports: dict[Reference, dict[Identifier, Port]] = defaultdict(dict)
    connected: set[Reference] = set()

    def bundle_port(component: Reference, names: list[Identifier]) -> Reference:
        """Add the port replacing ports `names` of `component`, return its name.

        Each port is in one bundle at most, except a sending port with several
        conduits (multicast): it gets a port per bundle.
        """
        for name in names:
            connected.add(component + name)
        if not component:
            return Reference(str(names[0]))  # Model port
        ports = model.components[component].ports
        original = ports[names[0]]
        # Named in the order that the component declares its ports
        ordered = [str(name) for name in ports if name in names]
        base = name = "__".join(ordered)
        number = 0
        # Unique among the new ports and the ports that are kept
        while Identifier(name) in new_ports[component] or (
            Identifier(name) in ports and Identifier(name) not in names
        ):
            number += 1
            name = f"{base}_{number}"
        new_ports[component][Identifier(name)] = Port(
            Identifier(name), original.operator, original.timeline
        )
        return Reference(name)

    conduits = []
    for bundle in bundles.values():
        first = bundle[0]
        sender = first.sending_component()
        receiver = first.receiving_component()
        sending = bundle_port(sender, [c.sending_port() for c in bundle])
        receiving = bundle_port(receiver, [c.receiving_port() for c in bundle])
        conduits.append(
            Conduit(str(sender + sending), str(receiver + receiving), first.filters)
        )

    components = []
    for component in model.components.values():
        ports = list(new_ports[component.name].values()) + [
            port
            for port in component.ports.values()
            if component.name + port.name not in connected
        ]
        collapsed = copy(component)
        collapsed.ports = Ports(ports)
        components.append(collapsed)
    result = copy(model)
    result.components = {c.name: c for c in components}
    result.conduits = conduits
    return result
