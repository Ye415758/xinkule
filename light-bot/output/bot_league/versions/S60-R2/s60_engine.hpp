#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <vector>

namespace s60 {

constexpr int MaxSize = 41;
constexpr int MaxCells = MaxSize * MaxSize;
constexpr int DeltaX[] = {0, 1, 0, -1};
constexpr int DeltaY[] = {-1, 0, 1, 0};
constexpr char Directions[] = "URDL";

inline int pop(std::uint64_t bits) {
#if (defined(__GNUC__) || defined(__clang__)) && !defined(S60_PORTABLE_BITS)
    return __builtin_popcountll(bits);
#else
    bits -= (bits >> 1) & UINT64_C(0x5555555555555555);
    bits = (bits & UINT64_C(0x3333333333333333)) +
           ((bits >> 2) & UINT64_C(0x3333333333333333));
    bits = (bits + (bits >> 4)) & UINT64_C(0x0f0f0f0f0f0f0f0f);
    return static_cast<int>((bits * UINT64_C(0x0101010101010101)) >> 56);
#endif
}

// The caller supplies a nonzero mask.
inline int first_bit(std::uint64_t bits) {
#if (defined(__GNUC__) || defined(__clang__)) && !defined(S60_PORTABLE_BITS)
    return __builtin_ctzll(bits);
#else
    return pop((bits & (std::uint64_t(0) - bits)) - 1);
#endif
}
inline int direction(char c) {
    for (int d = 0; d < 4; ++d) if (Directions[d] == c) return d;
    return -1;
}
inline std::array<int, 3> legal(int d) { return {d, (d + 1) % 4, (d + 3) % 4}; }

struct Mask {
    std::array<std::uint64_t, MaxSize> row{};
    bool has(int k, int n) const { return (row[k / n] >> (k % n)) & 1; }
    void put(int k, int n) { row[k / n] |= std::uint64_t(1) << (k % n); }
    void drop(int k, int n) { row[k / n] &= ~(std::uint64_t(1) << (k % n)); }
    int count(int n) const {
        int total = 0;
        for (int y = 0; y < n; ++y) total += pop(row[y]);
        return total;
    }
    bool empty(int n) const {
        for (int y = 0; y < n; ++y) if (row[y]) return false;
        return true;
    }
};

inline int overlap(const Mask& a, const Mask& b, int n) {
    int total = 0;
    for (int y = 0; y < n; ++y) total += pop(a.row[y] & b.row[y]);
    return total;
}

struct Move {
    int first = -1;
    int second = -1;
    int end = -1;
};

struct Board {
    int n = 0, cells = 0, max_turns = 600;
    std::uint64_t width = 0;
    std::array<int, 2> spawn{};
    std::array<char, MaxCells> tile{};
    std::array<unsigned char, MaxCells> steps{};
    std::array<std::array<int, 4>, MaxCells> adjacent{};
    std::array<std::array<Move, 4>, MaxCells> move{};
    Mask terrain, keys, capturable;
    std::array<Mask, 2> shop;

    void prepare() {
        cells = n * n;
        width = (std::uint64_t(1) << n) - 1;
        for (int s = 0; s < 2; ++s) {
            const int cx = spawn[s] % n, cy = spawn[s] / n;
            for (int y = std::max(0, cy - 1); y <= std::min(n - 1, cy + 1); ++y)
                for (int x = std::max(0, cx - 1); x <= std::min(n - 1, cx + 1); ++x)
                    shop[s].put(y * n + x, n);
        }
        for (int p = 0; p < cells; ++p) {
            if (tile[p] != '#') terrain.put(p, n);
            if (tile[p] == '*') keys.put(p, n);
            if (tile[p] != '#' && !shop[0].has(p, n) && !shop[1].has(p, n)) capturable.put(p, n);
            const int x = p % n, y = p / n;
            for (int d = 0; d < 4; ++d) {
                const int xx = x + DeltaX[d], yy = y + DeltaY[d];
                adjacent[p][d] = (xx >= 0 && xx < n && yy >= 0 && yy < n) ? yy * n + xx : -1;
            }
        }
        for (int p = 0; p < cells; ++p) {
            for (int d = 0; d < 4; ++d) {
                Move& m = move[p][d];
                m.first = adjacent[p][d];
                if (m.first < 0 || tile[m.first] == '#') {
                    m.first = -1;
                    continue;
                }
                if (steps[p] < 2) {
                    m.end = m.first;
                    continue;
                }
                m.second = adjacent[m.first][d];
                if (m.second >= 0 && tile[m.second] != '#') m.end = m.second;
                else m.second = -1;
            }
        }
    }
};

struct Beam {
    int pos = 0, dir = 0, restart = 0;
    bool alive = true;
};

struct State {
    std::array<Mask, 2> land{}, trail{};
    std::array<Beam, 2> beam{};
    std::array<int, 2> lead{};
    std::array<std::int64_t, 2> time_us{};
    int turn = 0;
};

inline int score(const Board& b, const Mask& land, int side) {
    int face = 0, edges = 0;
    for (int y = 0; y < b.n; ++y) {
        const auto inside = land.row[y];
        const auto edge_cells = inside & ~b.shop[side].row[y];
        face += pop(inside) + 2 * pop(inside & b.keys.row[y]);
        edges += 4 * pop(edge_cells) - pop(edge_cells & (inside << 1)) - pop(edge_cells & (inside >> 1));
        if (y) edges -= pop(edge_cells & land.row[y - 1]);
        if (y + 1 < b.n) edges -= pop(edge_cells & land.row[y + 1]);
    }
    return face - edges / 3;
}

inline std::uint64_t expand_row(std::uint64_t seeds, std::uint64_t free) {
    auto left = seeds, right = seeds;
    auto available_left = free, available_right = free;
    for (int shift = 1; shift <= 32; shift *= 2) {
        left |= (left << shift) & available_left;
        right |= (right >> shift) & available_right;
        available_left &= available_left << shift;
        available_right &= available_right >> shift;
    }
    return left | right;
}

inline Mask claim(const Board& b, const Mask& land, const Mask& trail) {
    Mask open, seen, result;
    std::array<int, MaxSize + 1> queue{};
    std::array<bool, MaxSize> pending{};
    int head = 0, tail = 0;
    auto enqueue = [&](int y) {
        if (pending[y]) return;
        pending[y] = true;
        queue[tail] = y;
        tail = (tail + 1) % queue.size();
    };
    const auto side_bits = std::uint64_t(1) | (std::uint64_t(1) << (b.n - 1));
    for (int y = 0; y < b.n; ++y) {
        open.row[y] = b.width & ~(land.row[y] | trail.row[y]);
        seen.row[y] = open.row[y] & (y == 0 || y == b.n - 1 ? b.width : side_bits);
        if (seen.row[y]) enqueue(y);
    }
    while (head != tail) {
        const int y = queue[head];
        head = (head + 1) % queue.size();
        pending[y] = false;
        const auto seeds = seen.row[y];
        if ((((seeds << 1) | (seeds >> 1)) & open.row[y] & ~seeds) != 0)
            seen.row[y] = expand_row(seeds, open.row[y]);
        for (int next : {y - 1, y + 1}) {
            if (next < 0 || next >= b.n) continue;
            const auto extra = seen.row[y] & open.row[next] & ~seen.row[next];
            if (extra) {
                seen.row[next] |= extra;
                enqueue(next);
            }
        }
    }
    for (int y = 0; y < b.n; ++y)
        result.row[y] = b.capturable.row[y] & ~land.row[y] & ~seen.row[y];
    return result;
}

inline void award(const Board& b, State& g, const std::array<bool, 2>& closers) {
    Mask won[2];
    for (int s = 0; s < 2; ++s) if (closers[s]) won[s] = claim(b, g.land[s], g.trail[s]);
    for (int y = 0; y < b.n; ++y) {
        const auto a = won[0].row[y] & ~won[1].row[y];
        const auto c = won[1].row[y] & ~won[0].row[y];
        g.land[0].row[y] = (g.land[0].row[y] | a) & ~c;
        g.land[1].row[y] = (g.land[1].row[y] | c) & ~a;
    }
    for (int s = 0; s < 2; ++s) if (closers[s]) g.trail[s] = {};
}

inline void drop_beam(State& g, int side) {
    g.beam[side].alive = false;
    g.beam[side].restart = 5;
    g.trail[side] = {};
}

inline void step(const Board& b, State& g, const std::array<int, 2>& cmd) {
    std::array<int, 2> steps{};
    std::array<bool, 2> cut{};
    for (int s = 0; s < 2; ++s) {
        Beam& me = g.beam[s];
        if (!me.alive) continue;
        if (cmd[s] >= 0 && cmd[s] < 4 && cmd[s] != (me.dir ^ 2)) me.dir = cmd[s];
        steps[s] = b.steps[me.pos];
    }
    for (int sub = 1; sub <= 2; ++sub) {
        std::array<bool, 2> moving{};
        std::array<int, 2> dest{};
        for (int s = 0; s < 2; ++s) {
            if (cut[s] || steps[s] < sub) continue;
            dest[s] = b.adjacent[g.beam[s].pos][g.beam[s].dir];
            if (dest[s] < 0 || b.tile[dest[s]] == '#') cut[s] = true;
            else moving[s] = true;
        }
        if (moving[0] && moving[1] &&
            (dest[0] == dest[1] || (dest[0] == g.beam[1].pos && dest[1] == g.beam[0].pos))) {
            for (int s = 0; s < 2; ++s) if (!g.land[s].has(dest[s], b.n)) {
                moving[s] = false;
                cut[s] = true;
            }
        }
        // No trail changes occur until both traversals have been evaluated.
        for (int s = 0; s < 2; ++s) if (moving[s]) {
            g.beam[s].pos = dest[s];
            for (int mark = 0; mark < 2; ++mark) if (g.trail[mark].has(dest[s], b.n)) cut[mark] = true;
        }
        std::array<bool, 2> closers{};
        for (int s = 0; s < 2; ++s) if (moving[s] && !cut[s]) {
            if (g.land[s].has(dest[s], b.n)) closers[s] = !g.trail[s].empty(b.n);
            else {
                g.trail[1 - s].drop(dest[s], b.n);
                g.trail[s].put(dest[s], b.n);
            }
        }
        if (closers[0] || closers[1]) award(b, g, closers);
    }
    for (int s = 0; s < 2; ++s) if (cut[s]) drop_beam(g, s);
    std::array<bool, 2> restart_cut{};
    for (int s = 0; s < 2; ++s) {
        Beam& me = g.beam[s];
        if (me.alive || cut[s] || --me.restart > 0) continue;
        me = {b.spawn[s], s == 0 ? 0 : 2, 0, true};
        restart_cut[1 - s] = g.trail[1 - s].has(me.pos, b.n);
    }
    for (int s = 0; s < 2; ++s) if (restart_cut[s] && g.beam[s].alive) drop_beam(g, s);
    for (int s = 0; s < 2; ++s) {
        const Beam& me = g.beam[s];
        if (me.alive && !g.land[s].has(me.pos, b.n)) {
            g.trail[1 - s].drop(me.pos, b.n);
            g.trail[s].put(me.pos, b.n);
        }
    }
    ++g.turn;
    const int a = score(b, g.land[0], 0), c = score(b, g.land[1], 1);
    if (a != c) ++g.lead[c > a];
}

}  // namespace s60
