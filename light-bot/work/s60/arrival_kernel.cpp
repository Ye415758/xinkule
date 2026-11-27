#include <algorithm>
#include <cstdint>
#include <vector>

// Input triples hold the first target, second target, and legal final target.
extern "C" void enemy_arrivals(
    int cells, const int* moves, int pos, int heading, int offset, int limit,
    int* distances, std::uint64_t* reached
) {
    const int words = (cells + 63) / 64;
    std::fill_n(distances, cells, limit + 2);
    std::fill_n(reached, (limit + 1) * words, 0);
    if (offset > limit) return;

    auto mark = [&](int cell, int time) {
        if (distances[cell] > time) {
            distances[cell] = time;
            reached[time * words + cell / 64] |= std::uint64_t{1} << (cell % 64);
        }
    };

    struct Node { int pos, heading, time; };
    std::vector<Node> queue;
    queue.reserve(4 * cells);
    std::vector<unsigned char> seen(4 * cells);
    mark(pos, offset);
    queue.push_back({pos, heading, offset});
    seen[4 * pos + heading] = 1;
    for (std::size_t head = 0; head < queue.size(); ++head) {
        const auto [cell, dir, time] = queue[head];
        if (time >= limit) continue;
        for (int direction : {dir, (dir + 3) % 4, (dir + 1) % 4}) {
            const int* move = moves + 3 * (4 * cell + direction);
            for (int i = 0; i < 2 && move[i] >= 0; ++i) mark(move[i], time + 1);
            if (move[2] < 0) continue;
            const int key = 4 * move[2] + direction;
            if (!seen[key]) {
                seen[key] = 1;
                queue.push_back({move[2], direction, time + 1});
            }
        }
    }
    for (int time = 1; time <= limit; ++time) {
        for (int word = 0; word < words; ++word) {
            reached[time * words + word] |= reached[(time - 1) * words + word];
        }
    }
}
