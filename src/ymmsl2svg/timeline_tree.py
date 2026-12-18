import heapq

from ymmsl.v0_2 import (
    Component,
    Conduit,
    Model,
    Operator,
    Port,
    Reference,
    Timeline,
    check_timelines,
)
from ymmsl.v0_2.timeline_resolver import MUSCLE_SETTINGS_IN, TimelineChecker


def build_timeline_tree(model: Model) -> "TimelineTree":
    """Build the tree of all timelines of a model and return its root."""
    checker = check_timelines(model)
    root = TimelineTree(Timeline(":"), None, checker)

    for component in model.components.values():
        component.timeline = checker.component_timeline(component.name)
        node = root[component.timeline.parent]
        node.add_component(component)

    root.calculate_component_order(model)
    return root


class TimelineTree:
    """One timeline of a model, with its components and its subtimelines (as
    subtrees).

    Determines what is in each timeline and the order of its components, the
    TimelineBlock built from it determines how it is drawn.
    """

    def __init__(
        self,
        timeline: Timeline,
        parent: "TimelineTree | None",
        checker: TimelineChecker,
    ) -> None:
        self.timeline = timeline
        """Timeline for this node."""
        self.parent = parent
        """Parent of this node, will be None for the root timeline."""
        self.checker = checker
        """Timelines of the model's components and ports."""

        self.children: dict[Reference, TimelineTree] = {}
        """Child timeline nodes for direct subtimelines."""
        self.components: list[Component] = []
        """Components that are part of this timeline."""
        self.parent_ports: dict[Component, list[Port]] = {}
        """O_I and S ports that send/receive in this timeline, by parent component."""

    @property
    def parent_components(self) -> list[Component]:
        """Parent components, i.e. those with O_I or S ports that send/receive in
        this timeline."""
        return list(self.parent_ports)

    def __getitem__(self, timeline: Timeline) -> "TimelineTree":
        """Get a sub-timeline of this one, creating a new one if required."""
        node = self
        for part in timeline:
            if part not in node.children:
                node.children[part] = TimelineTree(
                    node.timeline + part, node, self.checker
                )
            node = node.children[part]
        return node

    def add_component(self, component: Component) -> None:
        """Register a component with this timeline node"""
        self.components.append(component)
        for port in component.ports.values():
            if port.operator in (Operator.O_I, Operator.S):
                timeline = self.checker.timeline_for_port(component.name + port.name)
                node = self[timeline.relative_to(self.timeline)]
                node.parent_ports.setdefault(component, []).append(port)

    def connects_matching_timelines(self, conduit: Conduit) -> bool:
        """Whether a conduit connects two different timelines, which yMMSL only allows
        if they match: e.g. for an interact coupling or a timeline bridge.

        The timelines are compared without the part that the conduit's filters reduce
        or repeat (as in yMMSL's TimelineChecker.check_consistent): e.g. a `last` filter
        from "macro:micro" to "macro" connects the same timeline.
        """
        if not conduit.sending_component() or not conduit.receiving_component():
            return False  # Model ports
        sender = self.checker.timeline_for_port(conduit.sender, True)
        receiver = self.checker.timeline_for_port(conduit.receiver, True)
        # In a valid model, both have this length without the filtered part
        length = len(sender) - sum(f.is_reducer() for f in conduit.filters)
        return sender[:length] != receiver[:length]

    def goes_to_ancestor(self, conduit: Conduit, model: Model) -> bool:
        """Whether a conduit goes from a component to one of its ancestors (to an S
        port of it), leaving the sender's subtimeline upwards.

        Must be called on the root timeline.
        """
        if not conduit.sending_component() or not conduit.receiving_component():
            return False  # Model ports
        sender = model.components[conduit.sending_component()]
        receiver = model.components[conduit.receiving_component()]
        assert receiver.timeline is not None
        node = self[receiver.timeline.parent]
        return sender is not receiver and node._ancestor_of(sender) is receiver

    def calculate_component_order(self, model: Model) -> None:
        """Determine order of components in this timeline."""
        # Group all components with matching timelines
        component_groups = self._group_components(model)
        group_per_component = {}
        for i, group in enumerate(component_groups):
            for component in group:
                group_per_component[component] = i

        # Find dependencies between the groups
        group_deps: set[tuple[int, int]] = set()
        for sender, receiver in self._finit_dependencies(model):
            # Check that we don't have dependencies between components in the same group
            if group_per_component[sender] == group_per_component[receiver]:
                raise RuntimeError(
                    "Unsupported coupling graph: found an F_INIT connection between "
                    f"'{sender}' and '{receiver}', who also have matching child "
                    "timelines."
                )
            group_deps.add((group_per_component[sender], group_per_component[receiver]))

        # Sequence components
        new_components = []
        for idx in self._topological_sort(list(group_deps), len(component_groups)):
            # Component sequence within a group is determined in _group_components()
            new_components.extend(component_groups[idx])
        assert set(new_components) == set(self.components)
        self.components = new_components

        # Repeat for each subtimeline
        for subtl in self.children.values():
            subtl.calculate_component_order(model)

    def _group_components(self, model: Model) -> list[list[Component]]:
        """Group all components that (indirectly) have matching timelines.

        For example, a timeline bridge connecting two components A and B has the
        subtimelines ":bridge.A", matching ":A" of A, and ":bridge.B", matching ":B" of
        B. All three components are part of a single group.
        """
        matching_per_component: dict[Component, list[Component]] = {}
        for conduit in model.conduits:
            if not self.connects_matching_timelines(conduit):
                continue
            sender = self._ancestor_of(model.components[conduit.sending_component()])
            receiver = self._ancestor_of(
                model.components[conduit.receiving_component()]
            )
            if sender and receiver and sender is not receiver:
                for a, b in [(sender, receiver), (receiver, sender)]:
                    if b not in matching_per_component.setdefault(a, []):
                        matching_per_component[a].append(b)

        for comp, others in matching_per_component.items():
            if len(others) > 2:
                names = ", ".join(str(other.name) for other in others)
                raise RuntimeError(
                    f"Unsupported coupling graph: component '{comp.name}' has "
                    f"matching timelines with {len(others)} components ({names}), "
                    "but we support no more than 2."
                )

        component_groups = []
        done = set()
        for component in self.components:
            if component in done:
                continue
            if len(matching_per_component.get(component, [])) > 1:
                # We'll get back to this component later, the first component in the
                # group should be one with only a single matching timeline
                continue

            group = []
            next_component = component
            while next_component is not None:
                group.append(next_component)
                component = next_component
                next_component = None
                for comp in matching_per_component.get(component, []):
                    if comp not in group:
                        assert next_component is None
                        next_component = comp
            component_groups.append(group)
            done.update(group)

        # Sanity check
        if len(done) != len(self.components):
            raise RuntimeError(
                "Could not assign components into groups, this may be a bug or an "
                "unsupported coupling graph."
            )
        return component_groups

    def _ancestor_of(self, component: Component) -> Component | None:
        """Get the ancestor of the component in our timeline: the component itself, or
        the one it is below. None if it is not in our timeline or below."""
        assert component.timeline is not None
        if component.timeline.parent == self.timeline:
            return component
        try:
            subtl = component.timeline.parent.relative_to(self.timeline)
            # yMMSL names each subtimeline after its component, so it has one parent
            return self.children[subtl[0]].parent_components[0]
        except ValueError:  # component is not in a subtimeline
            return None

    def _finit_dependencies(self, model: Model) -> set[tuple[Component, Component]]:
        """Determine dependencies resulting from conduits connected to F_INIT ports.

        Returns a list of component pairs, where the second component depends on a
        message of the first component.
        """
        dependencies: set[tuple[Component, Component]] = set()
        # Determine dependencies between component groups
        for conduit in model.conduits:
            # Look for conduits connected to F_INIT ports relevant for this timeline
            if not conduit.sending_component() or not conduit.receiving_component():
                continue  # Ignore model ports
            receiver = model.components[conduit.receiving_component()]
            port = conduit.receiving_port()
            # MUSCLE3's built-in muscle_settings_in port is an undeclared F_INIT port
            if (
                port != MUSCLE_SETTINGS_IN
                and receiver.ports[port].operator is not Operator.F_INIT
            ):
                continue
            sender = model.components[conduit.sending_component()]

            # Both sender and receiver must be in our timeline, or a subtimeline
            sender_ancestor = self._ancestor_of(sender)
            receiver_ancestor = self._ancestor_of(receiver)
            if not sender_ancestor or not receiver_ancestor:
                continue  # Not both in our timeline or below
            if sender_ancestor is receiver_ancestor:
                # Sender and receiver have the same ancestor component in our timeline,
                # so we can ignore this conduit for sequencing this timeline
                continue
            dependencies.add((sender_ancestor, receiver_ancestor))
        return dependencies

    def _topological_sort(
        self, dependencies: list[tuple[int, int]], num_components: int
    ) -> list[int]:
        """Sort components topologically, use their index as tie breaker.

        Algorithm based on networkx.algorithms.dag.lexicographical_topological_sort, see
        https://networkx.org/documentation/stable/_modules/networkx/algorithms/dag.html#lexicographical_topological_sort
        """
        indegrees = [0] * num_components
        for _, to in dependencies:
            indegrees[to] += 1
        zero_indegree = [i for i in range(num_components) if indegrees[i] == 0]
        heapq.heapify(zero_indegree)

        order = []
        while zero_indegree:
            node = heapq.heappop(zero_indegree)
            order.append(node)
            for from_, to in dependencies:
                if from_ != node:
                    continue
                indegrees[to] -= 1
                if indegrees[to] == 0:
                    heapq.heappush(zero_indegree, to)

        if any(indegrees):
            raise ValueError("Graph contains a cycle")
        return order
