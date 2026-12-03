"""Domain exceptions for unrecoverable host setup conditions."""


class SetupRequired(RuntimeError):
    """Do not repeatedly retry a missing dependency or denied permission."""
