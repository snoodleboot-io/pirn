"""``DefineXMLGenerator`` — emit a CDISC Define-XML metadata snippet.

Emits a minimal Define-XML fragment (one ``ItemGroupDef`` with an
``ItemDef`` per variable) by string building, with attribute values
XML-escaped. It is not a complete Define-XML 2.x document and is not
validated against the schema.

Algorithm:
    1. Validate dataset_name and variables mapping.
    2. Build an ItemGroupDef element with ItemDef children.
    3. Return the XML string.

References:
    - CDISC. (2021). Define-XML v2.1 Specification.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from xml.sax import saxutils as xml_saxutils

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class DefineXMLGenerator(Knot):
    """Produce a Define-XML ``ItemGroupDef`` snippet for a dataset."""

    def __init__(
        self,
        *,
        dataset_name: Knot | str,
        variables: Knot | Mapping[str, Mapping[str, Any]],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(dataset_name=dataset_name, variables=variables, _config=_config, **kwargs)

    async def process(
        self,
        dataset_name: str,
        variables: Mapping[str, Mapping[str, Any]],
        **_: Any,
    ) -> str:
        """Build a Define-XML ItemGroupDef snippet for the dataset variables.

        Args:
            dataset_name: Non-empty name of the CDISC dataset.
            variables: Non-empty mapping of variable name to spec dict with 'type' and 'length'.

        Returns:
            String containing the ``ItemGroupDef`` element and its ``ItemDef`` children.

        Raises:
            ValueError: If dataset_name is empty, variables is empty, or specs lack required keys.
            TypeError: If variables is not a Mapping or a spec is not a Mapping.
        """
        if not isinstance(dataset_name, str) or not dataset_name:
            raise ValueError("DefineXMLGenerator: dataset_name must be a non-empty string")
        if not isinstance(variables, Mapping):
            raise TypeError("DefineXMLGenerator: variables must be a Mapping")
        if len(variables) == 0:
            raise ValueError("DefineXMLGenerator: variables must be non-empty")
        for var_name, spec in variables.items():
            if not isinstance(var_name, str) or not var_name:
                raise ValueError("DefineXMLGenerator: variable names must be non-empty strings")
            if not isinstance(spec, Mapping):
                raise TypeError(f"DefineXMLGenerator: variable {var_name!r} spec must be a Mapping")
            if "type" not in spec or "length" not in spec:
                raise ValueError(
                    f"DefineXMLGenerator: variable {var_name!r} spec must include 'type' and 'length'"
                )
        quote = xml_saxutils.quoteattr
        parts: list[str] = [
            f"<ItemGroupDef OID={quote('IG.' + dataset_name)} Name={quote(dataset_name)}>"
        ]
        for var_name, spec in variables.items():
            parts.append(
                f"<ItemDef OID={quote(f'IT.{dataset_name}.{var_name}')} "
                f"Name={quote(var_name)} "
                f"DataType={quote(str(spec['type']))} "
                f"Length={quote(str(spec['length']))}/>"
            )
        parts.append("</ItemGroupDef>")
        return "".join(parts)
