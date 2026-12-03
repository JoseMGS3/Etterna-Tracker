"""Timing-point tie-order candidate for Windows Etterna.

Behavioral reproduction of the median-of-three/ninther introsort partition
in Microsoft STL stl/inc/algorithm, revision 0cabaf3c7e0a73fe3040aabce40cd8833e80392b.
https://github.com/microsoft/STL/blob/0cabaf3c7e0a73fe3040aabce40cd8833e80392b/stl/inc/algorithm
Reference license: Apache-2.0 WITH LLVM-exception.
Not a claim about the historical compiler. The unimplemented heap fallback
fails closed; insertion sort ranges retain relative order of equal keys.
"""
from collections import Counter

MSVC_REFERENCE = "0cabaf3c7e0a73fe3040aabce40cd8833e80392b"
MSVC_POLICY = "msvc_stl_timing_ties_v1"


def msvc_timing_sort(points):
    values = list(points)
    original = Counter(values)

    def less(a, b):
        return values[a][0] < values[b][0]

    def swap(a, b):
        values[a], values[b] = values[b], values[a]

    def median3(a, b, c):
        if less(b, a):
            swap(b, a)
        if less(c, b):
            swap(c, b)
            if less(b, a):
                swap(b, a)

    def sort_range(lo, hi, budget):
        while hi - lo > 32:
            if budget <= 0:
                raise ValueError("MSVC timing sort heap fallback unsupported")
            mid, last = lo + (hi - lo) // 2, hi - 1
            if last - lo > 40:
                step = (hi - lo) // 8
                median3(lo, lo + step, lo + 2 * step)
                median3(mid - step, mid, mid + step)
                median3(last - 2 * step, last - step, last)
                median3(lo + step, mid, last - step)
            else:
                median3(lo, mid, last)
            # Contiguous equal pivot block [left,right).
            left, right = mid, mid + 1
            while lo < left and values[left - 1][0] == values[left][0]:
                left -= 1
            while right < hi and values[right][0] == values[left][0]:
                right += 1
            front, back = right, left
            while True:
                while front < hi:
                    if less(front, left):
                        break
                    if not less(left, front):
                        if right != front:
                            swap(right, front)
                        right += 1
                    front += 1
                while lo < back:
                    prev = back - 1
                    if less(left, prev):
                        break
                    if not less(prev, left):
                        left -= 1
                        if left != prev:
                            swap(left, prev)
                    back -= 1
                if back == lo and front == hi:
                    break
                if back == lo:
                    if right != front:
                        swap(left, right)
                    right += 1
                    swap(left, front)
                    left += 1
                    front += 1
                elif front == hi:
                    back -= 1
                    left -= 1
                    if back != left:
                        swap(back, left)
                    right -= 1
                    swap(left, right)
                else:
                    back -= 1
                    swap(front, back)
                    front += 1
            budget = (budget >> 1) + (budget >> 2)
            if left - lo < hi - right:
                sort_range(lo, left, budget)
                lo = right
            else:
                sort_range(right, hi, budget)
                hi = left
        values[lo:hi] = sorted(values[lo:hi], key=lambda point: point[0])

    sort_range(0, len(values), len(values))
    if Counter(values) != original or any(a[0] > b[0] for a, b in zip(values, values[1:])):
        raise ValueError("MSVC timing sort invariant failed")
    return values
