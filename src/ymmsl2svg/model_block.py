import logging
import sys
from functools import cmp_to_key

import svg
from ymmsl.v0_2 import Conduit, Identifier, Model, Operator, Port, Ports
from ymmsl.v0_2.timeline_resolver import MUSCLE_SETTINGS_IN

from ymmsl2svg.base import SvgBlock
from ymmsl2svg.conduit_router import ConduitRouter
from ymmsl2svg.settings import settings
from ymmsl2svg.timeline_block import TimelineBlock
from ymmsl2svg.timeline_layer import TimelineLayer
from ymmsl2svg.timeline_tree import build_timeline_tree

logger = logging.getLogger(__name__)


def add_muscle_settings_in(model: Model) -> None:
    """Declare MUSCLE3's built-in F_INIT port muscle_settings_in, as the first port,
    on each component that a conduit connects to it on: components have it without
    declaring it."""
    for conduit in model.conduits:
        if (
            conduit.receiving_component()
            and conduit.receiving_port() == MUSCLE_SETTINGS_IN
        ):
            component = model.components[conduit.receiving_component()]
            if MUSCLE_SETTINGS_IN not in component.ports:
                port = Port(MUSCLE_SETTINGS_IN, Operator.F_INIT)
                component.ports = Ports([port, *component.ports.values()])


class ModelBlock(SvgBlock):
    """SVG Block that represents a single Model, including its ports"""

    def __init__(self, model: Model) -> None:
        super().__init__()
        add_muscle_settings_in(model)
        self.model = model

        self._ports_per_operator = {
            op: [port for port in self.model.ports.values() if port.operator is op]
            for op in Operator
        }
        self.f_init_ports = self._ports_per_operator[Operator.F_INIT]
        self.o_f_ports = self._ports_per_operator[Operator.O_F]
        self.o_i_ports = self._ports_per_operator[Operator.O_I]
        self.s_ports = self._ports_per_operator[Operator.S]
        self.port_indices: dict[Identifier, int] = {}
        self.conduits_per_port: dict[Identifier, list[Conduit]] = {
            port: [] for port in self.model.ports
        }

        # Determine timelines
        self.timeline_tree = build_timeline_tree(self.model)

        # Create graph components
        self.timeline_layer = TimelineLayer()
        self.top_duct = self.timeline_layer.duct
        self.timeline_block = TimelineBlock(self.timeline_tree, self.timeline_layer)

        # Route conduits
        self.components = self.timeline_block.map_components()
        for conduit in self.model.conduits:
            sending_component = conduit.sending_component()
            receiving_component = conduit.receiving_component()
            self.components.get(sending_component, self).add_conduit(conduit)
            if sending_component != receiving_component:
                self.components.get(receiving_component, self).add_conduit(conduit)
        self.sort_ports_and_conduits()
        self.router = ConduitRouter(self)
        self.calc_layout()

        # We currently don't support drawing model S or O_I ports:
        if self.s_ports or self.o_i_ports:
            logger.warning(
                "Visualization of S ports and O_I ports on the model is not "
                "implemented. These ports will not be visible, and conduits from and "
                "to these conduits may be drawn incorrectly or not at all."
            )

    def add_conduit(self, conduit: Conduit) -> None:
        """Add a conduit going to / originating from a model port."""
        if len(conduit.sending_component()) == 0:
            portname = conduit.sending_port()
            self.conduits_per_port[portname].append(conduit)
        if len(conduit.receiving_component()) == 0:
            portname = conduit.receiving_port()
            self.conduits_per_port[portname].append(conduit)

    def sort_ports_and_conduits(self) -> None:
        """Sort ports for all components.

        Note: this function also registers conduits coming from model ports, which needs
        to happen after sorting input ports and before sorting the output ports
        (otherwise self.cmp_ports will not work).
        """
        if settings.resequence_ports:
            # Determine the sort order for all components
            self.component_sort_keys = self.timeline_block.get_component_sort_keys()
            # Sort key for output ports
            output_sort_key = cmp_to_key(self._output_cmp)
            # Sort F_INIT ports
            self.f_init_ports.sort(
                key=lambda port: output_sort_key(self.conduits_per_port[port.name]),
                reverse=True,
            )

        self.port_indices = {port.name: i for i, port in enumerate(self.f_init_ports)}

        if settings.resequence_ports:
            # Sort output ports of all components:
            self.timeline_block.sort_output_ports(output_sort_key)
            # And then input ports
            self.timeline_block.sort_input_ports(cmp_to_key(self._input_cmp))
            # Model O_F ports: those fed by earlier components go first
            self.o_f_ports.sort(key=self._o_f_sort_key)

    def _o_f_sort_key(self, port: Port) -> tuple[int, ...]:
        """Sort key for model O_F ports: the component sending to the port.

        Disconnected ports go first, like disconnected component ports (see
        _output_cmp).
        """
        conduits = self.conduits_per_port[port.name]
        if not conduits:  # disconnected port
            return ()
        assert len(conduits) == 1  # Only 1 conduit can connect to a model O_F port
        return self.component_sort_keys.get(conduits[0].sending_component(), ())

    def _sorted_component_keys(self, conduits: list[Conduit]) -> list[tuple[int, ...]]:
        """Return sorted component keys of the conduit receivers."""
        return sorted(
            self.component_sort_keys.get(conduit.receiving_component(), ())
            + (sys.maxsize,)  # Sort subtimelines of a component before the component
            for conduit in conduits
        )

    def _output_cmp(self, conduits1: list[Conduit], conduits2: list[Conduit]) -> int:
        """Comparison function for sorting O_I and O_F ports."""
        # NOTE: O_I is sorted left->right, O_F bottom->top
        # Sort disconnected ports first
        if not conduits1:
            return 0 if not conduits2 else -1
        if not conduits2:
            return 1
        # Conduits to an ancestor (an S port of it) leave the subtimeline upwards and
        # stop before any other conduit that goes up, so they go above all others
        tree, model = self.timeline_tree, self.model
        to_ancestor1 = any(tree.goes_to_ancestor(c, model) for c in conduits1)
        if to_ancestor1 != any(tree.goes_to_ancestor(c, model) for c in conduits2):
            return 1 if to_ancestor1 else -1
        # Check connected conduits
        component1_keys = self._sorted_component_keys(conduits1)
        component2_keys = self._sorted_component_keys(conduits2)
        for k1, k2 in zip(component1_keys, component2_keys, strict=False):
            if k1 == k2:
                continue
            return -1 if k1 < k2 else 1
        return -1 if len(conduits1) < len(conduits2) else 1

    def _input_cmp(self, conduits1: list[Conduit], conduits2: list[Conduit]) -> int:
        """Comparison function for sorting F_INIT and S ports."""
        # NOTE: F_INIT is sorted top->bottom, S left->right
        # Disconnected ports are last
        if not conduits1:
            return 0 if not conduits2 else 1
        if not conduits2:
            return -1
        # Input ports may have only one conduit:
        assert len(conduits1) == len(conduits2) == 1
        component1 = self.component_sort_keys.get(conduits1[0].sending_component(), ())
        component2 = self.component_sort_keys.get(conduits2[0].sending_component(), ())
        if component1 == component2:
            comp = self.components.get(conduits1[0].sending_component(), self)
            port1 = conduits1[0].sending_port()
            port2 = conduits2[0].sending_port()
            return comp.cmp_ports(port1, port2)
        destination = self.component_sort_keys[conduits1[0].receiving_component()]
        parent = destination[:-2]  # Drop the indices of the component and subtimeline
        # Conduits coming from our parent component are always first
        if component1 == parent:
            return -1
        if component2 == parent:
            return 1
        if (component1 <= parent) is (component2 <= parent):
            # Both are from a parent timeline, or both are from this timeline
            return -1 if component1 < component2 else 1
        # The port connected to the earlier timeline sould be earlier
        return -1 if component1 <= parent else 1

    def cmp_ports(self, port1: Identifier, port2: Identifier) -> int:
        """Comparison function for model ports"""
        return -1 if self.port_indices[port1] < self.port_indices[port2] else 1

    def calc_layout(self) -> None:
        """Calculate layout of all internal components.

        First the sizes of everything are calculated, bottom-up, then the positions,
        top-down (see SvgBlock).
        """
        margin = 2 * settings.port_margin  # Room for the model ports and border

        self.timeline_layer.calc_size()
        self.timeline_block.calc_size()
        self.timeline_layer.calc_position(margin)
        self.timeline_block.calc_position(margin, margin)

        self.width = self.timeline_block.width + 2 * margin
        # Make room for the lowest model port
        lowest_model_port = max(
            (
                *self._port_ypos(self.f_init_ports).values(),
                *self._port_ypos(self.o_f_ports).values(),
            ),
            default=0,
        )
        self.height = (
            max(
                margin + self.timeline_layer.total_height,
                lowest_model_port + settings.lane_margin / 2,
            )
            + margin
        )

    def _port_ypos(self, ports: list[Port]) -> dict[Identifier, float]:
        """Vertical position of each model port on one side of the model.

        A connected port is placed where its conduits connect (see
        ConduitRouter.model_port_position). The disconnected ports are stacked directly
        below the lowest connected port on that side, or from the top if there is none.
        """
        ypos = {
            port.name: self.router.model_port_position(port.name)[1]
            for port in ports
            if self.conduits_per_port[port.name]
        }
        y = max(ypos.values(), default=self.top_duct.y - settings.lane_margin / 2)
        for port in ports:
            if not self.conduits_per_port[port.name]:
                y += settings.lane_margin
                ypos[port.name] = y
        return ypos

    def to_svg(self) -> svg.G:
        pm = settings.port_margin
        group = super().to_svg()
        assert group.elements is not None
        model_block = svg.Rect(
            x=pm + settings.model_border / 2,
            y=pm + settings.model_border / 2,
            width=self.width - 2 * pm - settings.model_border,
            height=self.height - 2 * pm - settings.model_border,
            class_=["model"],
            id=f"model-{self.model.name}",
            elements=[svg.Title(text=f"Model: {self.model.name}")],
        )
        group.elements.append(model_block)
        # Draw the F_INIT and O_F ports (see _port_ypos)
        for ports, useid, x in (
            (self.f_init_ports, "#port-f_init", pm - settings.port_size),
            (self.o_f_ports, "#port-o_f", self.width - pm + settings.port_size),
        ):
            ypos = self._port_ypos(ports)
            for port in ports:
                y = ypos[port.name]
                title = svg.Title(text=str(port.name))
                group.elements.append(svg.Use(href=useid, x=x, y=y, elements=[title]))
        group.elements.append(self.timeline_block.to_svg())
        group.elements.append(self.router.to_svg())
        return group
