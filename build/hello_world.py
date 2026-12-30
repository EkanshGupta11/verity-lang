from dataclasses import dataclass as __verity_dataclass


class _VerityBorrowHandle:
    def __init__(self, owner, mutable):
        self.owner = owner
        self.mutable = mutable
        self.live = True
    def release(self):
        if not self.live:
            raise RuntimeError('borrow already released')
        self.owner._release(self.mutable)
        self.live = False

class _VerityCell:
    def __init__(self, value):
        self.value = value
        self.live = True
        self.shared = 0
        self.mutable = False
    def get(self):
        if not self.live:
            raise RuntimeError('use after move')
        if self.mutable:
            raise RuntimeError('owner accessed while mutably borrowed')
        return self.value
    def take(self):
        if not self.live:
            raise RuntimeError('use after move')
        if self.shared or self.mutable:
            raise RuntimeError('move while borrowed')
        self.live = False
        return self.value
    def set(self, value):
        if self.shared or self.mutable:
            raise RuntimeError('assignment while borrowed')
        self.value = value
        self.live = True
    def borrow(self, mutable):
        if not self.live:
            raise RuntimeError('borrow after move')
        if mutable and (self.shared or self.mutable):
            raise RuntimeError('conflicting mutable borrow')
        if not mutable and self.mutable:
            raise RuntimeError('shared borrow conflicts with mutable borrow')
        if mutable:
            self.mutable = True
        else:
            self.shared += 1
        return _VerityBorrowHandle(self, mutable)
    def _release(self, mutable):
        if mutable:
            if not self.mutable:
                raise RuntimeError('invalid mutable borrow release')
            self.mutable = False
        else:
            if self.shared <= 0:
                raise RuntimeError('invalid shared borrow release')
            self.shared -= 1

def _verity_refine(value, predicate):
    cell = _VerityCell(value)
    if not predicate(cell):
        raise AssertionError('Verity refinement obligation failed')
    return cell.get()

@__verity_dataclass(frozen=True, slots=True)
class _VerityADT:
    constructor_id: int
    fields: tuple

def hello():
    return 'Hello, world!'
