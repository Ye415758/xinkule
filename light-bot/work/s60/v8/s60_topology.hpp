#ifndef S60_TOPOLOGY_HPP
#define S60_TOPOLOGY_HPP

#include <algorithm>
#include <cstddef>
#include <limits>
#include <stdexcept>
#include <vector>

namespace s60 {

// Incremental weighted captures from blocking one outside-reachable cell.
// The closure graph traverses every unblocked cell, including terrain
// obstacles. Only capturable cells contribute their weights.
inline std::vector<int> outside_cut_gains(
    int size,
    const std::vector<unsigned char>& blocked,
    const std::vector<unsigned char>& capturable,
    const std::vector<int>& weights
) {
    if (size <= 0 || size > std::numeric_limits<int>::max() / size) {
        throw std::invalid_argument("invalid topology board size");
    }
    const int cell_count = size * size;
    const auto length = static_cast<std::size_t>(cell_count);
    if (blocked.size() != length || capturable.size() != length ||
        weights.size() != length) {
        throw std::invalid_argument("topology board arrays must match board size");
    }

    const auto on_boundary = [size](int cell) {
        const int x = cell % size;
        const int y = cell / size;
        return x == 0 || x == size - 1 || y == 0 || y == size - 1;
    };
    const int outside = cell_count;
    constexpr int outside_time = 0;
    int time = outside_time;
    std::vector<int> discovered(length, -1);
    std::vector<int> low(length);
    std::vector<int> gains(length);

    const auto visit = [&](const auto& self, int cell, int parent) -> int {
        discovered[cell] = low[cell] = ++time;
        // Every other boundary vertex has a back edge to virtual outside.
        if (parent != outside && on_boundary(cell)) {
            low[cell] = outside_time;
        }
        const int own_weight = capturable[cell] ? weights[cell] : 0;
        int subtree_weight = own_weight;
        int gain = own_weight;
        const int x = cell % size;
        const int y = cell / size;
        const int adjacent[] = {
            x > 0 ? cell - 1 : -1,
            x + 1 < size ? cell + 1 : -1,
            y > 0 ? cell - size : -1,
            y + 1 < size ? cell + size : -1,
        };
        for (const int next : adjacent) {
            if (next < 0 || next == parent || blocked[next]) {
                continue;
            }
            if (discovered[next] >= 0) {
                low[cell] = std::min(low[cell], discovered[next]);
                continue;
            }
            const int child_weight = self(self, next, cell);
            subtree_weight += child_weight;
            low[cell] = std::min(low[cell], low[next]);
            if (low[next] >= discovered[cell]) {
                gain += child_weight;
            }
        }
        gains[cell] = gain;
        return subtree_weight;
    };

    for (int cell = 0; cell < cell_count; ++cell) {
        if (on_boundary(cell) && !blocked[cell] && discovered[cell] < 0) {
            visit(visit, cell, outside);
        }
    }
    return gains;
}

}  // namespace s60

#endif
