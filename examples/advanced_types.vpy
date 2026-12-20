module advanced_types

type List[T] = Nil | Cons(head: T, tail: List[T])
type Status = Ready | Busy

fn identity[T](value: T) -> T:
    return value

fn option_value(value: Option[Int]) -> Int:
    match value:
        case Some(item):
            return item
        case None():
            return 0

fn positive(value: Int where value > 0) -> Int:
    return value

fn use() -> Int:
    let item = identity(7)
    return positive(item)

fn network_call() -> Int !{Network}:
    return 1

fn network_wrapper() -> Int !{Network}:
    return network_call()
