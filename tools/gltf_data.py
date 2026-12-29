"""Share buffer validation and node hierarchy checks across asset tools."""

from collections import deque

import numpy as np


def rows(
    buffer: bytes, view: dict, acc: dict, kind: type, width: int, *, sliced: bool
) -> np.ndarray:
    """Read an attribute from a full binary chunk or a sliced view."""
    dtype = np.dtype(kind).newbyteorder("<")
    size = dtype.itemsize * width
    stride = view.get("byteStride", size)
    count = acc["count"]
    offset = acc.get("byteOffset", 0)
    base = 0 if sliced else view.get("byteOffset", 0)
    length = view.get("byteLength", len(buffer) - base)
    if (
        not all(type(v) is int for v in (stride, count, offset, base, length))
        or min(offset, base) < 0
        or count < 1
        or stride < size
        or base + length > len(buffer)
        or offset + (count - 1) * stride + size > length
    ):
        raise ValueError("Атрибут glTF не помещается в bufferView")
    data = np.ndarray(
        (count, width), dtype, buffer, base + offset, (stride, dtype.itemsize)
    )
    return np.ascontiguousarray(data)


def hierarchy(nodes: list[dict]) -> tuple[dict[int, int], list[int], list[int]]:
    """Order parents before children, including disconnected components."""
    parents: dict[int, int] = {}
    for idx, node in enumerate(nodes):
        children = node.get("children", [])
        if not isinstance(children, list):
            raise ValueError("Ожидается список дочерних узлов")
        for child in children:
            if type(child) is not int or not 0 <= child < len(nodes):
                raise ValueError("Неверный индекс дочернего узла")
            if child in parents:
                raise ValueError("Повторная ссылка на дочерний узел")
            parents[child] = idx
    depth = [0] * len(nodes)
    queue = deque(i for i in range(len(nodes)) if i not in parents)
    order = []
    while queue:
        i = queue.popleft()
        order.append(i)
        for child in nodes[i].get("children", []):
            depth[child] = depth[i] + 1
            queue.append(child)
    if len(order) != len(nodes):
        raise ValueError("Цикл в дереве узлов glTF")
    return parents, order, depth
