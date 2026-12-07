"""In-memory, single-coordinator revision contract. No native file mutations."""
from dataclasses import dataclass
from hashlib import sha256
from typing import Mapping
from types import MappingProxyType


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class Artifact:
    id: str
    engine: str
    revision: int
    digest: str
    inputs: tuple[tuple[str, int], ...]


class Project:
    def __init__(self):
        self._items: dict[str, Artifact] = {}

    @property
    def artifacts(self) -> Mapping[str, Artifact]:
        return MappingProxyType(self._items)

    def stale(self, artifact_id: str) -> bool:
        if artifact_id not in self._items:
            raise ContractError(f"unknown artifact: {artifact_id}")
        visited: dict[str, bool] = {}
        def check(key: str) -> bool:
            if key not in visited:
                item = self._items[key]
                visited[key] = any(dep not in self._items or self._items[dep].revision != rev or check(dep) for dep, rev in item.inputs)
            return visited[key]
        return check(artifact_id)

    def publish(self, artifact_id: str, engine: str, content: bytes,
                *, expected_revision: int, inputs: Mapping[str, int] | None = None) -> Artifact:
        """Publish metadata for completed engine output; compare-and-swap on revision.

        Validation runs before replacing any record. This is not a file transaction.
        """
        if not isinstance(artifact_id, str) or not artifact_id.strip() or not isinstance(engine, str) or not engine.strip() or not isinstance(content, bytes):
            raise ContractError("artifact identity, owner and bytes required")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ContractError("invalid expected revision")
        previous = self._items.get(artifact_id)
        current = previous.revision if previous else 0
        if current != expected_revision:
            raise ContractError("revision conflict")
        if previous and previous.engine != engine:
            raise ContractError("engine ownership conflict")
        deps = dict(inputs or {})
        for dep, rev in deps.items():
            if not isinstance(dep, str) or type(rev) is not int or rev < 1:
                raise ContractError("invalid input revision")
            if dep == artifact_id:
                raise ContractError("dependency cycle")
            if dep not in self._items or self._items[dep].revision != rev or self.stale(dep):
                raise ContractError(f"missing or stale input: {dep}")
            stack = [dep]
            seen = set()
            while stack:
                key = stack.pop()
                if key == artifact_id:
                    raise ContractError("dependency cycle")
                if key not in seen:
                    seen.add(key)
                    stack.extend(d for d, _ in self._items[key].inputs)
        digest = sha256(content).hexdigest()
        ordered = tuple(sorted(deps.items()))
        if previous and previous.digest == digest and previous.inputs == ordered:
            return previous
        item = Artifact(artifact_id, engine, current + 1, digest, ordered)
        self._items[artifact_id] = item
        return item

    def release_blockers(self, required: tuple[str, ...]) -> tuple[str, ...]:
        """Check only revision consistency; not engineering or safety certification."""
        if not required:
            return ("no required artifacts specified",)
        return tuple(f"missing: {key}" if key not in self._items else f"stale: {key}"
                     for key in required if key not in self._items or self.stale(key))
