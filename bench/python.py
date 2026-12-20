"""CPython reference for the same bounded, non-overflowing workloads."""
from sys import argv
from time import perf_counter_ns


def triangular(n):
    total = 0
    for i in range(1, n + 1):
        total += i
    return total


def triangular_builtin(n):
    return sum(range(1, n + 1))


def squares(n):
    total = 0
    for i in range(1, n + 1):
        total += i * i
    return total


def multiples(n):
    total = 0
    for i in range(1, n + 1):
        if i % 3 == 0 or i % 5 == 0:
            total += i
    return total


def sum32(rounds):
    xs = list(range(-10, 22))
    total = 0
    for _ in range(rounds):
        total += sum(xs)
    return total


def update4(rounds):
    counts = [0] * 4
    for i in range(rounds):
        counts[i % 4] += 1
    return counts[0] + 2 * counts[1] + 3 * counts[2] + 4 * counts[3]


def scatter(rounds):
    bins = [0] * 256
    saved = bins.copy()
    for i in range(rounds):
        bins[i % 256] += 1
    assert sum(saved) == 0
    return sum(bins) + bins[17]


def route(width, height, seed):
    assert 1 <= width <= 1023 and 1 <= height <= 100000 and 0 <= seed <= 1000000
    row = [0] * 1023
    for y in range(height):
        for x in range(width):
            prior = row[x]
            if x > 0:
                left = row[x - 1]
                prior = left if y == 0 else min(prior, left)
            row[x] = prior + 1 + (x * 17 + y * 29 + x * y + seed) % 31
    return row[width - 1]


def packing(items, capacity, seed):
    assert 0 <= items <= 100000 and 0 <= capacity <= 255 and 0 <= seed <= 1000000
    table = [0] * 256
    total_weight = total_value = 0
    for i in range(items):
        weight, value = 1 + (i * 13 + seed) % 23, 5 + (i * 29 + seed * 7) % 73
        total_weight += weight
        total_value += value
        for j in range(capacity, weight - 1, -1):
            candidate = table[j - weight] + value
            if candidate > table[j]:
                table[j] = candidate
    assert table[0] == 0 and all(table[j] >= table[j - 1] for j in range(1, capacity + 1))
    assert table[capacity] <= total_value
    if total_weight <= capacity:
        assert table[capacity] == total_value
    return table[capacity]


if __name__ == "__main__":
    functions = {f.__name__: f for f in (triangular, triangular_builtin, squares, multiples,
                                         sum32, update4, scatter, route, packing)}
    function = functions[argv[1]]
    inputs = tuple(map(int, argv[3:]))
    if argv[2] == "timed":
        warm = function(*inputs)
        start = perf_counter_ns()
        result = function(*inputs)
        elapsed = perf_counter_ns() - start
        assert warm == result
        print(result)
        print(elapsed, 1000000000)
    else:
        assert argv[2] == "plain"
        print(function(*inputs))
