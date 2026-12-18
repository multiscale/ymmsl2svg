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

from copy import deepcopy
from itertools import groupby
from typing import cast

from ymmsl.v0_2 import (
    Conduit,
    Identifier,
    Model,
    Operator,
    Port,
    Ports,
    Reference,
    Timeline,
    check_timelines,
)
from ymmsl.v0_2.timeline_resolver import MUSCLE_SETTINGS_IN

_Key = tuple[Reference, str, Timeline | None]


def collapse_conduits(model: Model) -> Model:
    """Return a copy of the model with one conduit per dependency (see module docs).

    The timelines of the result are checked when the SVG generation builds its
    timeline tree, so a collapse that breaks them fails there with yMMSL's error.
    """
    check_timelines(model)

    model = deepcopy(model)  # Deepcopy to not overwrite the original model

    merged: dict[Reference, Reference] = {}  # Original port -> port that replaces it
    new_ports: dict[Reference, Port] = {}
    conduit_groups = []

    def _port_key(port_ref: Reference) -> _Key:
        """Key for a sender/receiver port: (component, operator, timeline)."""
        component, name = port_ref[:-1], cast(Identifier, port_ref[-1])
        if component and name == MUSCLE_SETTINGS_IN:
            return (component, MUSCLE_SETTINGS_IN, None)  # Built-in port, never merged
        port = (model if not component else model.components[component]).ports[name]
        return (component, port.operator.name, port.timeline)

    def conduit_sender_key(conduit: Conduit) -> _Key:
        """Key to group conduits per (component, operator, timeline) of the sender."""
        return _port_key(conduit.sender)

    def conduit_receiver_key(conduit: Conduit) -> _Key:
        """Key to group conduits per (component, operator, timeline) of the receiver."""
        return _port_key(conduit.receiver)

    def merge_ports(key: _Key, ports: list[Reference]) -> None:
        """Create a new port for these original ports and register in merged."""
        component, operator, timeline = key
        if operator == MUSCLE_SETTINGS_IN:  # MUSCLE3's built-in port, undeclared
            new_ports[component + MUSCLE_SETTINGS_IN] = Port(
                MUSCLE_SETTINGS_IN, Operator.F_INIT
            )
            merged.update({port: component + MUSCLE_SETTINGS_IN for port in ports})
            return
        port_names = [str(port[-1]) for port in ports]
        new_port = Port(Identifier("__".join(port_names)), Operator[operator], timeline)
        new_ports[component + new_port.name] = new_port
        merged.update({port: component + new_port.name for port in ports})

    # Merge all sending ports with the same operator and timeline
    model.conduits.sort(key=conduit_sender_key)
    for send_key, send_group in groupby(model.conduits, key=conduit_sender_key):
        send_group = list(send_group)
        merge_ports(send_key, sorted(set(conduit.sender for conduit in send_group)))

        # Merge all receiving ports with the same operator and timeline
        send_group.sort(key=conduit_receiver_key)
        for recv_key, recv_group in groupby(send_group, key=conduit_receiver_key):
            recv_group = list(recv_group)
            merge_ports(recv_key, [conduit.receiver for conduit in recv_group])
            conduit_groups.append(recv_group)

    # Overwrite conduits by the merged ones:
    model.conduits = [
        Conduit(str(merged[g[0].sender]), str(merged[g[0].receiver]), g[0].filters)
        for g in conduit_groups
    ]

    # Replace ports
    for name, owner in [(Reference([]), model), *model.components.items()]:
        # In the order of the first port each replaces, disconnected ports left out
        replacing = [merged[name + p] for p in owner.ports if name + p in merged]
        owner.ports = Ports([new_ports[port] for port in dict.fromkeys(replacing)])

    return model
