"""The order ``Shed.topological_order`` produced before PIR-854, as a test oracle."""

from __future__ import annotations

from pirn.engine.shed.shed import Shed
from pirn.engine.shed.shed_error import ShedError


class ReferenceTopologicalOrder:
    """Kahn's algorithm with the ready list re-sorted after every pop.

    This is ``Shed.topological_order`` exactly as it shipped before PIR-854
    replaced the re-sort with a heap.  It costs O(n^2) when *n* knots are ready
    at once, so it only serves the tests that check the shipping order still
    matches it, knot for knot.
    """

    @staticmethod
    def order(shed: Shed) -> list[str]:
        """Return the pre-PIR-854 topological order of *shed*.

        Raises:
            ShedError: The shed holds a cycle.
        """
        in_degree: dict[str, int] = {kid: 0 for kid in shed.knots}
        for edges in shed.edges_by_child.values():
            for e in edges:
                in_degree[e.child_id] += 1
        ready = sorted(kid for kid, in_deg in in_degree.items() if in_deg == 0)
        order: list[str] = []
        while ready:
            knot_id = ready.pop(0)
            order.append(knot_id)
            new_ready: list[str] = []
            for child_id in shed.children_by_parent.get(knot_id, []):
                in_degree[child_id] -= 1
                if in_degree[child_id] == 0:
                    new_ready.append(child_id)
            ready = sorted(ready + new_ready)
        if len(order) != len(shed.knots):
            raise ShedError("cycle detected during topological sort")
        return order
