module examples.calculator

fn square(value: Int) -> Int:
    return value * value

fn sum_of_squares(a: Int, b: Int) -> Int:
    let first = square(a)
    let second = square(b)
    return first + second
