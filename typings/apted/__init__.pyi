"""Public apted 1.0.3 interfaces used by the tree distance calculator."""

from codesim.units import Node

type Mapping = list[tuple[Node | None, Node | None]]

class Config:
    """Provide the edit costs and mapping cost calculation.

    Attributes:
        valuecls: Numeric type used for intermediate costs.
    """

    valuecls: type[int | float]

    def rename(self, node1: Node, node2: Node) -> float:
        """Compute the substitution cost.

        Args:
            node1: Source node.
            node2: Target node.

        Returns:
            Cost of changing the source label into the target label.
        """

    def mapping_cost(self, mapping: Mapping) -> float:
        """Sum the costs of mapped operations.

        Args:
            mapping: Matched and unmatched node pairs.

        Returns:
            Total edit cost.
        """

class APTED:
    """Calculate the distance and mapping for two ordered trees."""

    def __init__(self, tree1: Node, tree2: Node, config: Config) -> None:
        """Initialize the comparison.

        Args:
            tree1: Source root.
            tree2: Target root.
            config: Cost model and node accessors.
        """

    def compute_edit_distance(self) -> float:
        """Compute the minimum transformation cost.

        Returns:
            Raw distance before size normalization.
        """

    def compute_edit_mapping(self) -> Mapping:
        """Recover the node correspondences for an optimal edit sequence.

        Returns:
            Paired nodes with None on missing sides.
        """
