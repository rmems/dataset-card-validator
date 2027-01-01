"""Offline checks for Hugging Face dataset card declarations and release drift."""

from .declaration import (
    body_section,
    load_declaration,
    metadata_yaml,
    validate_declaration,
)
from .drift import check_drift, format_report_text, report_json
from .errors import (
    CardFormatError,
    CardValidationError,
    DeclarationError,
    InventoryError,
    SchemaError,
)
from .inventory import (
    Inventory,
    InventoryFile,
    build_inventory,
    dump_inventory,
    load_inventory,
    validate_inventory,
)
from .readme import apply_declaration, readme_schema, render_readme
from .schema import (
    TypeNode,
    declaration_schema,
    diff_schemas,
    flatten_nodes,
    infer_records,
    unflatten_nodes,
)

__version__ = "0.1.0"

__all__ = (
    "CardFormatError",
    "CardValidationError",
    "DeclarationError",
    "Inventory",
    "InventoryError",
    "InventoryFile",
    "SchemaError",
    "TypeNode",
    "__version__",
    "apply_declaration",
    "body_section",
    "build_inventory",
    "check_drift",
    "declaration_schema",
    "diff_schemas",
    "dump_inventory",
    "flatten_nodes",
    "format_report_text",
    "infer_records",
    "load_declaration",
    "load_inventory",
    "metadata_yaml",
    "readme_schema",
    "render_readme",
    "report_json",
    "unflatten_nodes",
    "validate_declaration",
    "validate_inventory",
)
