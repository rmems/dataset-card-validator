"""Exceptions raised for invalid offline inputs."""

from __future__ import annotations


class CardValidationError(ValueError):
    """Base class for invalid declarations, inventories, or READMEs."""


class DeclarationError(CardValidationError):
    """A declaration file is missing, unreadable, or does not validate."""


class InventoryError(CardValidationError):
    """A release inventory is invalid or describes a different dataset."""


class CardFormatError(CardValidationError):
    """An existing card README cannot be parsed or updated safely."""


class SchemaError(CardValidationError):
    """A schema field path or type expression is invalid."""
