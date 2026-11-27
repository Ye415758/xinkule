#ifndef S60_MINCUT_HPP
#define S60_MINCUT_HPP

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <limits>
#include <vector>

namespace s60 {
namespace minimum_cut_detail {

class Flow {
    using Clock = std::chrono::steady_clock;

    struct Arc {
        int target;
        int reverse_index;
        std::int64_t capacity;
    };

public:
    Flow(int vertices, Clock::time_point deadline)
        : graph_(vertices), level_(vertices), next_(vertices), queue_(vertices),
          deadline_(deadline) {
        for (auto& outgoing : graph_) {
            outgoing.reserve(6);
        }
    }

    void add_arc(int from, int to, std::int64_t capacity) {
        const int reverse = static_cast<int>(graph_[to].size());
        graph_[to].push_back({from, static_cast<int>(graph_[from].size()), 0});
        graph_[from].push_back({to, reverse, capacity});
    }

    bool exhausted() {
        if (++checkpoint_ % 64 == 0 && Clock::now() >= deadline_) {
            expired_ = true;
        }
        return expired_;
    }

    bool find_finite_cut(int source, int sink, std::int64_t infinite) {
        std::int64_t value = 0;
        while (build_levels(source, sink)) {
            std::fill(next_.begin(), next_.end(), 0);
            while (value < infinite) {
                const std::int64_t pushed = push(source, sink, infinite - value);
                if (pushed == 0) {
                    break;
                }
                value += pushed;
            }
            if (expired_ || value >= infinite) {
                return false;
            }
        }
        return !expired_ && Clock::now() < deadline_;
    }

    bool reachable(int node) const { return level_[node] >= 0; }

private:
    bool build_levels(int source, int sink) {
        std::fill(level_.begin(), level_.end(), -1);
        level_[source] = 0;
        int head = 0;
        int tail = 0;
        queue_[tail++] = source;
        while (head < tail) {
            if (exhausted()) {
                return false;
            }
            const int vertex = queue_[head++];
            for (const Arc& arc : graph_[vertex]) {
                if (arc.capacity > 0 && level_[arc.target] == -1) {
                    level_[arc.target] = level_[vertex] + 1;
                    queue_[tail++] = arc.target;
                }
            }
        }
        return level_[sink] != -1;
    }

    std::int64_t push(int vertex, int sink, std::int64_t bound) {
        if (exhausted()) {
            return 0;
        }
        if (vertex == sink) {
            return bound;
        }
        auto& outgoing = graph_[vertex];
        for (int& k = next_[vertex]; k < static_cast<int>(outgoing.size()); ++k) {
            Arc& arc = outgoing[k];
            if (arc.capacity > 0 && level_[arc.target] == level_[vertex] + 1) {
                const auto pushed = push(arc.target, sink, std::min(bound, arc.capacity));
                if (pushed > 0) {
                    arc.capacity -= pushed;
                    graph_[arc.target][arc.reverse_index].capacity += pushed;
                    return pushed;
                }
                if (expired_) {
                    return 0;
                }
            }
        }
        return 0;
    }

    std::vector<std::vector<Arc>> graph_;
    std::vector<int> level_;
    std::vector<int> next_;
    std::vector<int> queue_;
    Clock::time_point deadline_;
    unsigned int checkpoint_ = 0;
    bool expired_ = false;
};

}  // namespace minimum_cut_detail

// blocked removes current friendly territory and trace from the closure graph.
// A nonpositive cost makes a cell unpurchasable without removing its adjacency.
// Targets cannot be purchased. An empty answer indicates that no finite, nonempty
// cut has been proved by the deadline. Returned cells are a planning hypothesis.
inline std::vector<int> minimum_vertex_cut(
    int n,
    const std::vector<unsigned char>& blocked,
    const std::vector<int>& cost,
    const std::vector<int>& targets,
    std::chrono::steady_clock::time_point deadline =
        std::chrono::steady_clock::time_point::max()) {
    using Clock = std::chrono::steady_clock;
    if (n <= 0 || targets.empty() || Clock::now() >= deadline) {
        return {};
    }
    const std::int64_t board_size = static_cast<std::int64_t>(n) * n;
    if (board_size > (std::numeric_limits<int>::max() - 2) / 2 ||
        blocked.size() != static_cast<std::size_t>(board_size) ||
        cost.size() != blocked.size()) {
        return {};
    }
    const int cells = static_cast<int>(board_size);
    std::vector<unsigned char> terminal(cells, 0);
    bool has_target = false;
    for (int target : targets) {
        if (target < 0 || target >= cells) {
            return {};
        }
        if (!blocked[target]) {
            terminal[target] = 1;
            has_target = true;
        }
    }
    if (!has_target) {
        return {};
    }
    std::int64_t infinite = 1;
    for (int cell = 0; cell < cells; ++cell) {
        if (!blocked[cell] && !terminal[cell] && cost[cell] > 0) {
            infinite += cost[cell];
        }
    }
    const int source = 2 * cells;
    const int sink = source + 1;
    minimum_cut_detail::Flow flow(sink + 1, deadline);
    for (int y = 0; y < n; ++y) {
        if (Clock::now() >= deadline) {
            return {};
        }
        for (int x = 0; x < n; ++x) {
            const int cell = y * n + x;
            if (blocked[cell]) {
                continue;
            }
            const int input = 2 * cell;
            const int output = input + 1;
            const std::int64_t capacity = !terminal[cell] && cost[cell] > 0
                ? static_cast<std::int64_t>(cost[cell]) : infinite;
            flow.add_arc(input, output, capacity);
            if (terminal[cell]) {
                flow.add_arc(output, sink, infinite);
            }
            if (x == 0 || x + 1 == n || y == 0 || y + 1 == n) {
                flow.add_arc(source, input, infinite);
            }
            if (x + 1 < n && !blocked[cell + 1]) {
                flow.add_arc(output, 2 * (cell + 1), infinite);
                flow.add_arc(2 * (cell + 1) + 1, input, infinite);
            }
            if (y + 1 < n && !blocked[cell + n]) {
                flow.add_arc(output, 2 * (cell + n), infinite);
                flow.add_arc(2 * (cell + n) + 1, input, infinite);
            }
        }
    }
    if (!flow.find_finite_cut(source, sink, infinite)) {
        return {};
    }
    std::vector<int> result;
    for (int cell = 0; cell < cells; ++cell) {
        if (!blocked[cell] && !terminal[cell] && cost[cell] > 0 &&
            flow.reachable(2 * cell) && !flow.reachable(2 * cell + 1)) {
            result.push_back(cell);
        }
    }
    return result;
}

}  // namespace s60

#endif  // S60_MINCUT_HPP
