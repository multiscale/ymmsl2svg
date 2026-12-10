import heapq

from ymmsl.v0_2 import (
    Component,
    Model,
    Operator,
    Port,
    Reference,
    Timeline,
    check_timelines,
)
from ymmsl.v0_2.timeline_resolver import TimelineChecker


def build_timeline_tree(model: Model) -> "TimelineTree":
    """Build the tree of all timelines of a model and return its root."""
    if model.matching_timelines:
        raise NotImplementedError(
            "Visualization of matching timelines is not yet implemented."
        )
    checker = check_timelines(model)
    root = TimelineTree(Timeline(":"), None)

    for component in model.components.values():
        component.timeline = checker.component_timeline(component.name)
        node = root[component.timeline.parent]
        node.add_component(component, checker)

    root.calculate_component_order(model)
    return root


class TimelineTree:
    """One timeline of a model, with its components and its subtimelines (as
    subtrees).

    Determines what is in each timeline and the order of its components, the
    TimelineBlock built from it determines how it is drawn.
    """

    def __init__(self, timeline: Timeline, parent: "TimelineTree | None") -> None:
        self.timeline = timeline
        """Timeline for this node."""
        self.parent = parent
        """Parent of this node, will be None for the root timeline."""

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
                node.children[part] = TimelineTree(node.timeline + part, node)
            node = node.children[part]
        return node

    def add_component(self, component: Component, checker: TimelineChecker) -> None:
        """Register a component with this timeline node"""
        self.components.append(component)
        for port in component.ports.values():
            if port.operator in (Operator.O_I, Operator.S):
                timeline = checker.timeline_for_port(component.name + port.name)
                node = self[timeline.relative_to(self.timeline)]
                node.parent_ports.setdefault(component, []).append(port)

    def calculate_component_order(self, model: Model) -> None:
        """Determine order of components in this timeline."""
        # Find dependencies between the components, by their index
        index = {component: i for i, component in enumerate(self.components)}
        dependencies = [
            (index[sender], index[receiver])
            for sender, receiver in self._finit_dependencies(model)
        ]

        # Sequence components
        order = self._topological_sort(dependencies, len(self.components))
        self.components = [self.components[i] for i in order]

        # Repeat for each subtimeline
        for subtl in self.children.values():
            subtl.calculate_component_order(model)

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
            if receiver.ports[conduit.receiving_port()].operator is not Operator.F_INIT:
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
