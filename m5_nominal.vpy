module nominal_runtime

type Point = Point(x: Int, y: Int)

fn sum(self: Point) -> Int:
    return self.x + self.y

fn translated(self: Point, dx: Int) -> Point:
    return Point(self.x + dx, self.y)

fn main() -> Int:
    let point: Point = Point(19, 23)
    let shifted: Point = point.translated(5)
    return shifted.sum()
