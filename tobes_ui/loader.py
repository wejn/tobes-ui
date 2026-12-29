"""Class to load spectrum data"""

# pylint: disable=too-many-instance-attributes

from abc import ABC, abstractmethod

from tobes_ui.logger import LOGGER
from tobes_ui.spectrometer import Spectrum
from tobes_ui.types import format_typed_target, parse_typed_target

class Loader(ABC):
    """Generic file loader for tobes"""
    _registry = []
    _loader_types = {}
    priority: int = 0

    @classmethod
    def loader_types(cls):
        """Return registered loader types"""
        return list(cls._loader_types.keys())

    @classmethod
    @abstractmethod
    def from_file(cls, file: str) -> Spectrum:
        """Load Spectrum from given file."""

    def __init_subclass__(
        cls,
        registered_types: list[str] = None,
        priority: int = 0,
        **kwargs,
    ):
        super().__init_subclass__(**kwargs)
        cls.priority = priority
        Loader._registry.append(cls)
        for type_ in registered_types or []:
            Loader._loader_types[type_] = cls

    @classmethod
    def load(cls, file: str) -> tuple[Spectrum, str]:
        """Method for loading Spectrum in a generic fashion.

        Returns Spectrum and canonical file name (type:filename or type=filename).
        """
        import tobes_ui.loaders # pylint: disable=import-outside-toplevel, unused-import

        type_, file_id = parse_typed_target(
            file,
            Loader._loader_types,
            kind='loader',
            check_path_exists=True,
        )
        if type_ is not None:
            LOGGER.debug("Trying loader type=%s with id=%s", type_, file_id)
            try:
                spectrum = Loader._loader_types[type_].from_file(file_id)
                LOGGER.debug("Success with type: %s", type_)
                return (spectrum, format_typed_target(type_, file_id))
            except Exception as ex:  # pylint: disable=broad-exception-caught
                LOGGER.debug("Loader type=%s doesn't work: %s", type_, ex)
                raise ValueError(f"Couldn't initialize loader {type_}: {ex}") from ex

        LOGGER.debug("Brute-forcing loaders for %s", file)
        # Brute force (lower priority value runs first; ties keep registration order)
        for loader_cls in sorted(Loader._registry, key=lambda c: c.priority):
            LOGGER.debug("Trying loader class: %s", loader_cls)
            try:
                spectrum = loader_cls.from_file(file)
                type_ = next((t for t, c in Loader._loader_types.items() if c == loader_cls), None)
                if type_ is None:  # shouldn't happen
                    LOGGER.warning('BUG: No idea what type "%s" is -- native?', file)
                    type_ = 'garble'
                LOGGER.debug("Success with class: %s (type: %s)", loader_cls, type_)
                return (spectrum, format_typed_target(type_, file))
            except Exception as ex:  # pylint: disable=broad-exception-caught
                LOGGER.debug("Loader type=%s doesn't work: %s", loader_cls, ex)

        raise ValueError(f'No loader implementation can take {file} as input')
