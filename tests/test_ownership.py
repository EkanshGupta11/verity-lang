import pytest

from verity.ownership import BorrowKind, OwnershipError, OwnershipLedger


def test_move_invalidates_source_and_transfers_owner() -> None:
    ledger = OwnershipLedger()
    source = ledger.declare("socket")
    destination = ledger.move(source)
    with pytest.raises(OwnershipError, match="already moved"):
        ledger.use(source)
    ledger.use(destination)


def test_move_is_rejected_while_borrowed() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("file")
    ledger.borrow(owner, BorrowKind.SHARED)
    with pytest.raises(OwnershipError, match="while it is borrowed"):
        ledger.move(owner)


def test_multiple_shared_borrows_are_allowed() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("buffer")
    first = ledger.borrow(owner, BorrowKind.SHARED)
    second = ledger.borrow(owner, BorrowKind.SHARED)
    assert len(ledger.active_borrows(owner)) == 2
    ledger.release(first)
    ledger.release(second)


def test_mutable_borrow_is_exclusive() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("buffer")
    ledger.borrow(owner, BorrowKind.MUTABLE)
    with pytest.raises(OwnershipError, match="exclusive"):
        ledger.borrow(owner, BorrowKind.SHARED)
    with pytest.raises(OwnershipError, match="exclusive"):
        ledger.borrow(owner, BorrowKind.MUTABLE)


def test_shared_borrows_block_mutable_borrow() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("buffer")
    ledger.borrow(owner, BorrowKind.SHARED)
    with pytest.raises(OwnershipError, match="exclusive"):
        ledger.borrow(owner, BorrowKind.MUTABLE)


def test_borrows_must_end_before_their_region() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("file")
    ledger.enter_region()
    ledger.borrow(owner, BorrowKind.SHARED)
    with pytest.raises(OwnershipError, match="live borrows"):
        ledger.leave_region()


def test_releasing_borrow_allows_owner_move() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("file")
    borrow = ledger.borrow(owner, BorrowKind.MUTABLE)
    ledger.release(borrow)
    moved = ledger.move(owner)
    ledger.use(moved)


def test_region_local_owner_is_not_visible_after_region_exit() -> None:
    ledger = OwnershipLedger()
    ledger.enter_region()
    local = ledger.declare("temporary")
    ledger.leave_region()
    with pytest.raises(OwnershipError, match="not live"):
        ledger.use(local)


def test_borrow_cannot_be_used_after_release() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("socket")
    borrow = ledger.borrow(owner, BorrowKind.SHARED)
    ledger.release(borrow)
    with pytest.raises(OwnershipError, match="no longer live"):
        ledger.use_borrow(borrow)


def test_move_cannot_escape_to_an_outer_region() -> None:
    ledger = OwnershipLedger()
    owner = ledger.declare("resource")
    inner = ledger.enter_region()
    with pytest.raises(OwnershipError, match="escaping moves"):
        ledger.move(owner, destination_region=0)
    moved = ledger.move(owner, destination_region=inner)
    ledger.use(moved)
