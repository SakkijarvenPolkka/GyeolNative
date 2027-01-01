# Piecewise polynomial replay

This optional scalar profile covers one or more signed i64 inputs and a
signed i64 result. Use `proof: pieces` in an ordinary hosted `@spec`.
It does not change `poly`, `auto`, `symbolic` or the default sweep.
The JSON method is `piecewise`. Companion formats v1 through v8 cannot describe it. Replay the raw report and the object.

~~~gy
@spec {
    range0: -1000000 1000000
    proof: pieces
    result: mul(max(x0,0),max(x0,0))
}
fn positive_square(x:i64)->i64 {
    let y=max(0,x);
    return y*y;
}
fn main()->i64 { return positive_square(7); }
~~~

## Basis of the decision

Start from the entire declared integer box. Check addition, subtraction
and multiplication by interval propagation in each live expression of
the reference and of the decoded leaf. This profile requires signed i64
bounds at every such operation on both sides. If an enclosure is too
wide to establish those bounds, fail conservatively. Operand order is
significant. Signed min and max include decoded comparison and selection
pairs. Take the minimum or maximum of the two lower bounds and likewise
of the upper bounds. An order is resolved when the high endpoint of one operand is at most
the low endpoint of the other. Mere intersection at a singleton does
not suffice. For example, zero is inside the interval [-1,1]. Identical
subexpressions also have a fixed choice. Compare full constants, input
identities and operator trees modulo commutation of add, multiply, min
and max. Both subexpressions still have to pass all signed bounds.

A selection whose inputs overlap strictly may change its chosen
polynomial. Among axes with a positive degree in an unresolved selection,
bisect the widest non-singleton axis at its lower midpoint. Prefer the
last argument on equal widths. Use unsigned differences of signed
endpoints. This gives disjoint inclusive children [lo,mid] and
[mid+1,hi] covering the parent. Visit both. Never infer a decision from
one sample or from agreement at the endpoints.

When every selection is resolved, each result is a polynomial on the
remaining box. Input degrees are unit vectors. Constants have degree
zero. Use the sum for multiplication and the componentwise maximum
otherwise, including both operands of a resolved selection. For each
axis, clip one plus the maximum result degree to the length of the
interval. Evaluate the complete Cartesian product of that many
consecutive integers starting at the lower endpoint. Forward differences
then establish equality on the entire box. A saturated degree can only
succeed when the full corresponding axis fits the remaining allowance.

The union of these local decisions covers the declared domain. The
report contains the number of final boxes as `pieces` and their **total**
number of concrete points as `cases`. Both are independently recomputed.
The signature determines the number of axes. A single degree column is reused for every axis. Per-axis flags select split candidates without a bit mask. For c equal to two plus the live operation count, the planner charges c squared for class comparisons, c times (4 + arity) per visited box and c for each grid point. It checks all products against the available work by division first. Each export can declare `work: N` immediately before `proof: pieces`. Every split has two nonempty children.
Insufficient work, missing coverage, unknown operations, invalid evidence
or an unproved signed range cannot produce a successful claim.

On disagreement the first reported point follows the ordinary signed
order with argument zero varying fastest. Compare witnesses across
all boxes. Within a box a smaller counterexample cannot lie outside
the checked prefix of a dimension. At a fixed setting of every other
axis, agreement on that prefix forces agreement along the entire axis.

## Scope

This is a bounded decision, not an optimizer. It can handle clipping,
dead bands, saturation and products where each comparison can be
resolved on a modest number of subdomains. A long diagonal frontier can
exhaust the budget. Division, bitwise operations and floating-point
identities are outside this profile. Neither an inconclusive interval
nor a timeout is a counterexample. New modes require matching raw
evidence and a checker that implements the method. See
[image replay](scalar-image.md) and [physical limits](leaf-resources.md)
for the independent trust boundaries.
