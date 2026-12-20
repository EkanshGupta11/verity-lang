module examples.arithmetic

fn nonnegative_square(value: Int) -> Int:
    requires value >= 0
    ensures result >= 0
    return value * value

fn clamp_nonnegative(value: Int) -> Int:
    if value >= 0:
        return value
    else:
        return 0
