"""Load the packaged suite and offline evidence data."""

from importlib.resources import files
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import ValidationError
from yaml.events import AliasEvent
from yaml.nodes import MappingNode

from backend.models.assessment import EvidenceSet, StrictModel, Suite

_MAX_INPUT_BYTES = 8 * 1024 * 1024
_Model = TypeVar("_Model", bound=StrictModel)


class InputError(ValueError):
    """An assessment input could not be read or validated."""


class _UniqueKeyLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(AliasEvent):
            raise InputError("YAML aliases are not supported in assessment inputs.")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, MappingNode):
            return super().construct_mapping(node, deep=deep)
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise InputError("Assessment input fields must have string keys.")
            if key in keys:
                raise InputError("Assessment inputs must not repeat mapping keys.")
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


def _load(path: Path | None, default_name: str, model: type[_Model]) -> _Model:
    source = files("test_suites").joinpath(default_name) if path is None else path
    try:
        with source.open("rb") as stream:
            data = stream.read(_MAX_INPUT_BYTES + 1)
        if len(data) > _MAX_INPUT_BYTES:
            raise InputError("Assessment input exceeds the 8 MiB file limit.")
        return model.model_validate(yaml.load(data.decode("utf-8-sig"), Loader=_UniqueKeyLoader))
    except ValidationError as exc:
        # Error locations can contain caller-supplied field names; report only counts.
        count = exc.error_count()
        raise InputError(f"Invalid {model.__name__} fields ({count} validation errors).") from None
    except (yaml.YAMLError, RecursionError):
        raise InputError(f"Invalid YAML or JSON in {model.__name__}.") from None
    except (UnicodeError, OSError):
        raise InputError(f"Could not read {model.__name__} as UTF-8.") from None


def load_suite(path: Path | None = None) -> Suite:
    return _load(path, "owasp-2026.yaml", Suite)


def load_evidence(path: Path | None = None) -> EvidenceSet:
    return _load(path, "benchmark.json", EvidenceSet)
