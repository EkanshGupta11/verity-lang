"""Lexical ownership and borrowing enforcement primitives.

This checker is deliberately independent of parser syntax. The front end can
lower explicit move/borrow operations into this API without depending on a
runtime Python object model. It implements conservative, non-escaping lexical
borrows; it does not pretend ordinary Python references are safe resources.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto


class OwnershipError(ValueError):
    """Raised when an ownership or borrowing rule is violated."""


class BorrowKind(Enum):
    SHARED = auto()
    MUTABLE = auto()


@dataclass(frozen=True, slots=True, order=True)
class OwnerId:
    value: int

    def __post_init__(self) -> None:
        if self.value < 0:
            raise ValueError("owner identity must be non-negative")


@dataclass(frozen=True, slots=True, order=True)
class BorrowId:
    value: int

    def __post_init__(self) -> None:
        if self.value < 0:
            raise ValueError("borrow identity must be non-negative")


@dataclass(frozen=True, slots=True)
class BorrowRecord:
    borrow_id: BorrowId
    owner_id: OwnerId
    kind: BorrowKind
    region: int


@dataclass(slots=True)
class _OwnerRecord:
    name: str
    region: int
    moved: bool = False


class OwnershipLedger:
    """A conservative lexical ownership state machine for resource values.

    Each declared owner is unique. Moving invalidates its source. Multiple
    shared borrows may coexist; a mutable borrow is exclusive. Borrows must be
    explicitly released before their lexical region ends. Owners cannot be
    moved or used while borrowed.
    """

    def __init__(self) -> None:
        self._owners: dict[OwnerId, _OwnerRecord] = {}
        self._borrows: dict[BorrowId, BorrowRecord] = {}
        self._next_owner = 0
        self._next_borrow = 0
        self._regions: list[int] = [0]
        self._next_region = 1

    @property
    def current_region(self) -> int:
        return self._regions[-1]

    def enter_region(self) -> int:
        region = self._next_region
        self._next_region += 1
        self._regions.append(region)
        return region

    def leave_region(self) -> None:
        if len(self._regions) == 1:
            raise OwnershipError("cannot leave the root ownership region")
        region = self._regions[-1]
        live = [item for item in self._borrows.values() if item.region == region]
        if live:
            raise OwnershipError("cannot leave a region with live borrows")
        if any(not item.moved and item.region == region for item in self._owners.values()):
            # Lexical destruction is permitted; the owner simply ceases to be
            # addressable outside the region.
            pass
        self._regions.pop()
        for owner_id, record in tuple(self._owners.items()):
            if record.region == region:
                del self._owners[owner_id]

    def declare(self, name: str) -> OwnerId:
        if not name or not name.isidentifier():
            raise OwnershipError("owner name must be a non-empty identifier")
        owner_id = OwnerId(self._next_owner)
        self._next_owner += 1
        self._owners[owner_id] = _OwnerRecord(name, self.current_region)
        return owner_id

    def _owner(self, owner_id: OwnerId) -> _OwnerRecord:
        record = self._owners.get(owner_id)
        if record is None:
            raise OwnershipError(f"owner {owner_id.value} is not live in this region")
        if record.moved:
            raise OwnershipError(f"owner '{record.name}' was already moved")
        return record

    def _active_borrows(self, owner_id: OwnerId) -> list[BorrowRecord]:
        return [item for item in self._borrows.values() if item.owner_id == owner_id]

    def use(self, owner_id: OwnerId) -> None:
        self._owner(owner_id)

    def move(self, owner_id: OwnerId, *, destination_region: int | None = None) -> OwnerId:
        source = self._owner(owner_id)
        if self._active_borrows(owner_id):
            raise OwnershipError("cannot move an owner while it is borrowed")
        region = self.current_region if destination_region is None else destination_region
        if region != self.current_region:
            raise OwnershipError(
                "moves may only target the current lexical region; escaping moves are forbidden"
            )
        source.moved = True
        moved_id = OwnerId(self._next_owner)
        self._next_owner += 1
        self._owners[moved_id] = _OwnerRecord(source.name, region)
        return moved_id

    def borrow(self, owner_id: OwnerId, kind: BorrowKind) -> BorrowId:
        if not isinstance(kind, BorrowKind):
            raise OwnershipError("borrow kind must be SHARED or MUTABLE")
        self._owner(owner_id)
        active = self._active_borrows(owner_id)
        if kind is BorrowKind.MUTABLE and active:
            raise OwnershipError("mutable borrow requires exclusive access")
        if kind is BorrowKind.SHARED and any(
            item.kind is BorrowKind.MUTABLE for item in active
        ):
            raise OwnershipError("shared borrow requires exclusive access and conflicts with a live mutable borrow")
        borrow_id = BorrowId(self._next_borrow)
        self._next_borrow += 1
        self._borrows[borrow_id] = BorrowRecord(
            borrow_id, owner_id, kind, self.current_region
        )
        return borrow_id

    def use_borrow(self, borrow_id: BorrowId) -> BorrowRecord:
        record = self._borrows.get(borrow_id)
        if record is None:
            raise OwnershipError(f"borrow {borrow_id.value} is no longer live")
        if record.region not in self._regions:
            raise OwnershipError("borrow outlived its lexical region")
        self._owner(record.owner_id)
        return record

    def release(self, borrow_id: BorrowId) -> None:
        if borrow_id not in self._borrows:
            raise OwnershipError(f"borrow {borrow_id.value} is not live")
        del self._borrows[borrow_id]

    def active_borrows(self, owner_id: OwnerId) -> tuple[BorrowRecord, ...]:
        self._owner(owner_id)
        return tuple(self._active_borrows(owner_id))


    def fork(self) -> OwnershipLedger:
        """Clone the complete ownership state for a control-flow successor."""
        clone = OwnershipLedger()
        clone._owners = {
            owner_id: _OwnerRecord(record.name, record.region, record.moved)
            for owner_id, record in self._owners.items()
        }
        clone._borrows = dict(self._borrows)
        clone._next_owner = self._next_owner
        clone._next_borrow = self._next_borrow
        clone._regions = list(self._regions)
        clone._next_region = self._next_region
        return clone

    def require_same_state(self, other: OwnershipLedger, *, context: str) -> None:
        """Require exact ownership agreement at a control-flow join.

        This intentionally rejects branch-dependent moves and borrows until
        the language has an explicit ownership-phi representation. Accepting
        a join with divergent owner identities would make later uses unsound.
        """
        left_owners = {
            key: (value.name, value.region, value.moved)
            for key, value in self._owners.items()
        }
        right_owners = {
            key: (value.name, value.region, value.moved)
            for key, value in other._owners.items()
        }
        if (
            left_owners != right_owners
            or self._borrows != other._borrows
            or self._regions != other._regions
            or self._next_owner != other._next_owner
            or self._next_borrow != other._next_borrow
            or self._next_region != other._next_region
        ):
            raise OwnershipError(
                f"ownership states diverge at {context}; branch-dependent "
                "moves or borrows are unsupported"
            )

    @staticmethod
    def require_loop_invariant(
        entry: OwnershipLedger, back_edge: OwnershipLedger
    ) -> None:
        """Reject loop back-edges that change ownership state."""
        entry.require_same_state(back_edge, context="loop back-edge")
