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

def sum(__verity_arg_0):
    __verity_symbol_0 = _VerityCell(__verity_arg_0)
    return (__verity_fn_5f5f7665726974795f6e6f6d696e616c5f6765745f506f696e745f78(__verity_symbol_0.get()) + __verity_fn_5f5f7665726974795f6e6f6d696e616c5f6765745f506f696e745f79(__verity_symbol_0.get()))

def translated(__verity_arg_0, __verity_arg_1):
    __verity_symbol_0 = _VerityCell(__verity_arg_0)
    __verity_symbol_1 = _VerityCell(__verity_arg_1)
    return _VerityADT(0, ((__verity_fn_5f5f7665726974795f6e6f6d696e616c5f6765745f506f696e745f78(__verity_symbol_0.get()) + __verity_symbol_1.get()), __verity_fn_5f5f7665726974795f6e6f6d696e616c5f6765745f506f696e745f79(__verity_symbol_0.get())))

def main():
    __verity_symbol_0 = _VerityCell(_VerityADT(0, (19, 23)))
    __verity_symbol_1 = _VerityCell(translated(__verity_symbol_0.get(), 5))
    return sum(__verity_symbol_1.get())

def __verity_fn_5f5f7665726974795f6e6f6d696e616c5f6765745f506f696e745f78(__verity_arg_0):
    __verity_symbol_0 = _VerityCell(__verity_arg_0)
    __verity_match_0 = __verity_symbol_0.get()
    if __verity_match_0.constructor_id == 0:
        __verity_symbol_1 = _VerityCell(__verity_match_0.fields[0])
        __verity_symbol_2 = _VerityCell(__verity_match_0.fields[1])
        return __verity_symbol_1.get()
    else:
        raise AssertionError('invalid closed-ADT constructor tag')

def __verity_fn_5f5f7665726974795f6e6f6d696e616c5f6765745f506f696e745f79(__verity_arg_0):
    __verity_symbol_0 = _VerityCell(__verity_arg_0)
    __verity_match_1 = __verity_symbol_0.get()
    if __verity_match_1.constructor_id == 0:
        __verity_symbol_1 = _VerityCell(__verity_match_1.fields[0])
        __verity_symbol_2 = _VerityCell(__verity_match_1.fields[1])
        return __verity_symbol_2.get()
    else:
        raise AssertionError('invalid closed-ADT constructor tag')
