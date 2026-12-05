"""Reproducible industrial electronics scenario. All identifiers are fictitious."""
from .core import Lot

SOURCE = "FAULTY-CAP-203"


def build(groups: int, units_per_line: int):
    if groups < 1 or units_per_line < 1:
        raise ValueError("groups and units per line must be positive")
    lots = [Lot(SOURCE, "component", "purchase")]
    edges = []
    for g in range(groups):
        prefix = f"LINE-{g:04}"
        def add(suffix, kind, operation, parents=(), inventory="", incomplete=False):
            k = f"{prefix}/{suffix}"
            lots.append(Lot(k, kind, operation, inventory, incomplete))
            edges.extend((parent, k) for parent in parents)
            return k
        good = add("verified-capacitors", "component", "purchase")
        pcbs = add("bare-boards", "component", "purchase")
        caps = SOURCE if g % 11 == 0 else good
        split1 = add("cap-reel-A", "batch", "split", (caps,))
        split2 = add("cap-reel-B", "batch", "split", (caps,))
        merged = add("populated-boards", "batch", "merge", (split1, split2, pcbs))
        rework = add("rework-verified-boards", "batch", "rework", (merged, good))
        if g % 7 == 0:
            unclear = add("supplier-gap", "component", "external", incomplete=True)
        else:
            unclear = good
        shared = add("alternate-boards", "batch", "assembly", (unclear, pcbs))
        for n in range(units_per_line):
            inv = "shipped" if n % 5 == 0 else "stock"
            for name, parent in (("A", merged), ("B", rework), ("C", shared), ("D", pcbs)):
                add(f"UNIT-{name}-{n:04}", "unit", "assembly", (parent,), inventory=inv)
    return lots, edges


def expected(groups: int, units_per_line: int):
    """Closed-form partition of the synthetic fixture; no graph queries."""
    affected_lines = (groups + 10) // 11
    incomplete_lines = (groups + 6) // 7
    shipped_per_line = (units_per_line + 4) // 5
    stock_per_line = units_per_line - shipped_per_line
    affected_lanes = affected_lines * 2
    unknown_lanes = incomplete_lines
    clean_lanes = groups * 4 - affected_lanes - unknown_lanes
    return {k: {"shipped": n * shipped_per_line, "stock": n * stock_per_line}
            for k,n in (("confirmed", affected_lanes), ("unknown", unknown_lanes),
                        ("not_linked", clean_lanes))}
