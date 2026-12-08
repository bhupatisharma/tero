from __future__ import annotations

import numpy as np
from numba import njit


@njit(cache=True)
def _less(
    left: int,
    right: int,
    g_score: np.ndarray,
    heuristic: np.ndarray,
) -> bool:
    left_f = g_score[left] + heuristic[left]
    right_f = g_score[right] + heuristic[right]
    if left_f != right_f:
        return left_f < right_f
    if g_score[left] != g_score[right]:
        return g_score[left] < g_score[right]
    return left < right


@njit(cache=True)
def _sift_up(
    heap: np.ndarray,
    positions: np.ndarray,
    index: int,
    g_score: np.ndarray,
    heuristic: np.ndarray,
) -> None:
    while index > 0:
        parent = (index - 1) // 2
        if not _less(heap[index], heap[parent], g_score, heuristic):
            break
        first = heap[index]
        second = heap[parent]
        heap[index] = second
        heap[parent] = first
        positions[first] = parent
        positions[second] = index
        index = parent


@njit(cache=True)
def _sift_down(
    heap: np.ndarray,
    positions: np.ndarray,
    size: int,
    index: int,
    g_score: np.ndarray,
    heuristic: np.ndarray,
) -> None:
    while True:
        left = index * 2 + 1
        if left >= size:
            break
        right = left + 1
        smallest = left
        if right < size and _less(heap[right], heap[left], g_score, heuristic):
            smallest = right
        if not _less(heap[smallest], heap[index], g_score, heuristic):
            break
        first = heap[index]
        second = heap[smallest]
        heap[index] = second
        heap[smallest] = first
        positions[first] = smallest
        positions[second] = index
        index = smallest


@njit(cache=True)
def astar(
    costs: np.ndarray,
    step_distances: np.ndarray,
    step_distances_by_row: bool,
    heuristic: np.ndarray,
    row_steps: np.ndarray,
    column_steps: np.ndarray,
    start_id: int,
    goal_id: int,
) -> tuple[np.ndarray, float, int]:
    height, width = costs.shape
    node_count = height * width
    g_score = np.full(node_count, np.inf, dtype=np.float64)
    parents = np.full(node_count, -1, dtype=np.int32)
    positions = np.full(node_count, -1, dtype=np.int32)
    heap = np.empty(min(node_count, 1024), dtype=np.int32)
    g_score[start_id] = 0.0
    positions[start_id] = 0
    heap[0] = start_id
    size = 1
    expanded = 0

    while size > 0:
        current_id = heap[0]
        size -= 1
        positions[current_id] = -2
        if size > 0:
            last_id = heap[size]
            heap[0] = last_id
            positions[last_id] = 0
            _sift_down(heap, positions, size, 0, g_score, heuristic)

        if current_id == goal_id:
            return parents, g_score[current_id], expanded

        expanded += 1
        row = current_id // width
        column = current_id - row * width
        current_cost = costs[row, column]

        for direction in range(8):
            row_step = row_steps[direction]
            column_step = column_steps[direction]
            neighbor_row = row + row_step
            neighbor_column = column + column_step
            if (
                neighbor_row < 0
                or neighbor_row >= height
                or neighbor_column < 0
                or neighbor_column >= width
            ):
                continue
            neighbor_cost = costs[neighbor_row, neighbor_column]
            if neighbor_cost < 0:
                continue
            if row_step != 0 and column_step != 0:
                if (
                    costs[neighbor_row, column] < 0
                    or costs[row, neighbor_column] < 0
                ):
                    continue

            neighbor_id = neighbor_row * width + neighbor_column
            if positions[neighbor_id] == -2:
                continue
            distance_row = row if step_distances_by_row else 0
            movement_distance = step_distances[distance_row, direction]
            tentative_g = current_cost * 0.5
            tentative_g = (
                g_score[current_id]
                + movement_distance * (tentative_g + neighbor_cost * 0.5)
            )
            if tentative_g >= g_score[neighbor_id]:
                continue
            parents[neighbor_id] = current_id
            g_score[neighbor_id] = tentative_g
            position = positions[neighbor_id]
            if position == -1:
                if size == heap.size:
                    grown_heap = np.empty(min(node_count, heap.size * 2), dtype=np.int32)
                    grown_heap[:size] = heap[:size]
                    heap = grown_heap
                heap[size] = neighbor_id
                positions[neighbor_id] = size
                size += 1
                _sift_up(heap, positions, size - 1, g_score, heuristic)
            else:
                _sift_up(heap, positions, position, g_score, heuristic)

    return parents, np.inf, expanded
