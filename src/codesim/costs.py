"""Define edit costs for normalized nodes."""

from dataclasses import dataclass

from apted import Config

from codesim.units import Node


@dataclass
class Costs(Config):
    """Combine APTED's unit insertion and deletion costs with fractional relabeling.

    Attributes:
        weight: Contribution of original spelling to the cost of a local name.
        valuecls: Numeric type used by APTED.
    """

    weight: float
    def __post_init__(self) -> None:
        """Use integer arithmetic when spelling carries no fractional cost."""
        self.valuecls = int if self.weight in (0, 1) else float

    def rename(self, node1: Node, node2: Node) -> float:
        """Compute the cost of substituting one label for another.

        Args:
            node1: Source node.
            node2: Target node.

        Returns:
            Cost in the unit interval, weighting spelling only for two locals.
        """
        if node1.kind != node2.kind:
            return 1
        value_cost = 0 if node1.value == node2.value else 1
        if not node1.spelling or not self.weight:
            return value_cost
        spelling_cost = 0 if node1.spelling == node2.spelling else 1
        if self.weight == 1:
            return spelling_cost
        return self.weight * spelling_cost + (1 - self.weight) * value_cost
