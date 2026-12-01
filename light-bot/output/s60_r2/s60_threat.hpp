#pragma once

#include "s60_engine.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <climits>
#include <cstdint>
#include <cstdlib>
#include <vector>

namespace s60 {

constexpr int ThreatMaxHorizon = 8;
constexpr int ThreatMaxPly = ThreatMaxHorizon * 2;

struct ThreatCell {
    unsigned char turn = 255;
    unsigned char substep = 255;
};

struct ThreatReach {
    std::array<ThreatCell, MaxCells> earliest{};
    std::array<Mask, ThreatMaxPly + 1> by_ply{};
    Mask attack_cells{};
    int earliest_attack_ply = INT_MAX;
};

struct ThreatMap {
    std::array<ThreatReach, 2> reach{};
    std::array<Mask, ThreatMaxPly + 1> meeting_cells{};
    Mask invaded_land[2]{};
    int horizon = 0;
    int manhattan_gap = INT_MAX;
    bool relevant = false;
};

struct ThreatValue {
    int own_downs = 0;
    int enemy_downs = 0;
    int own_alive = 0;
    int enemy_alive = 0;
    int score_margin = 0;
    int lead_margin = 0;
};

inline bool threat_better(const ThreatValue& a, const ThreatValue& b) {
    if (a.own_downs != b.own_downs) return a.own_downs < b.own_downs;
    if (a.enemy_downs != b.enemy_downs) return a.enemy_downs > b.enemy_downs;
    if (a.own_alive != b.own_alive) return a.own_alive > b.own_alive;
    if (a.enemy_alive != b.enemy_alive) return a.enemy_alive < b.enemy_alive;
    if (a.score_margin != b.score_margin) return a.score_margin > b.score_margin;
    return a.lead_margin > b.lead_margin;
}

struct ThreatDecision {
    ThreatMap map{};
    ThreatValue value{};
    int action = -1;
    int nodes = 0;
    bool complete = false;
    bool forced_attack = false;
};

class ThreatAnalyzer {
    using Clock = std::chrono::steady_clock;

    struct SearchContext {
        const Board& board;
        int seat;
        Clock::time_point deadline;
        int node_limit;
        int nodes = 0;
        bool aborted = false;

        ThreatValue evaluate(const State& state) const {
            ThreatValue value;
            value.own_alive = state.beam[seat].alive ? 1 : 0;
            value.enemy_alive = state.beam[1 - seat].alive ? 1 : 0;
            value.score_margin = score(board, state.land[seat], seat)
                               - score(board, state.land[1 - seat], 1 - seat);
            value.lead_margin = state.lead[seat] - state.lead[1 - seat];
            return value;
        }

        static ThreatValue lowest() {
            return {INT_MAX, INT_MIN, 0, 1, INT_MIN, INT_MIN};
        }

        static ThreatValue highest() {
            return {0, INT_MAX, 1, 0, INT_MAX, INT_MAX};
        }

        static void add_transition(const State& before, const State& after,
                                   int seat, ThreatValue& value) {
            const auto down = [](const Beam& old_beam, const Beam& new_beam) {
                if (old_beam.alive) return !new_beam.alive;
                // A beam whose final repair turn expires can respawn and be
                // immediately cut by the opposing trail in the same turn.
                return old_beam.restart <= 1 && !new_beam.alive;
            };
            value.own_downs += down(before.beam[seat], after.beam[seat]) ? 1 : 0;
            value.enemy_downs += down(before.beam[1 - seat], after.beam[1 - seat]) ? 1 : 0;
        }

        ThreatValue solve(const State& state, int depth,
                          const ThreatValue& alpha, const ThreatValue& beta) {
            if (depth <= 0) return evaluate(state);
            if (aborted) return evaluate(state);
            if (++nodes > node_limit || Clock::now() >= deadline) {
                aborted = true;
                return evaluate(state);
            }

            const int enemy = 1 - seat;
            const auto own_actions = state.beam[seat].alive
                ? legal(state.beam[seat].dir) : std::array<int, 3>{-1, -1, -1};
            const auto enemy_actions = state.beam[enemy].alive
                ? legal(state.beam[enemy].dir) : std::array<int, 3>{-1, -1, -1};
            const int own_count = state.beam[seat].alive ? 3 : 1;
            const int enemy_count = state.beam[enemy].alive ? 3 : 1;

            ThreatValue best = lowest();
            for (int i = 0; i < own_count; ++i) {
                ThreatValue worst = highest();
                ThreatValue local_beta = beta;
                for (int j = 0; j < enemy_count; ++j) {
                    State next = state;
                    std::array<int, 2> commands{-1, -1};
                    commands[seat] = own_actions[i];
                    commands[enemy] = enemy_actions[j];
                    step(board, next, commands);

                    ThreatValue candidate = solve(next, depth - 1, alpha, local_beta);
                    add_transition(state, next, seat, candidate);
                    if (threat_better(worst, candidate)) worst = candidate;

                    // The minimizing opponent has already found a reply no
                    // better than the maximizing side's existing alpha.
                    if (!threat_better(worst, alpha)) break;
                    if (threat_better(local_beta, worst)) local_beta = worst;
                    if (aborted) break;
                }
                if (threat_better(worst, best)) best = worst;
                if (threat_better(best, alpha)) {
                    // alpha is passed by value, so this bound is local to this
                    // node and cannot leak into sibling root actions.
                    if (!threat_better(best, beta) && !threat_better(beta, best)) break;
                }
                if (aborted) break;
            }
            return best;
        }
    };

    static int manhattan(int a, int b, int n) {
        return std::abs(a % n - b % n) + std::abs(a / n - b / n);
    }

    static void mark(ThreatReach& reach, const Board& board, int side,
                     int cell, int ply) {
        if (cell < 0 || ply < 0 || ply > ThreatMaxPly) return;
        reach.by_ply[ply].put(cell, board.n);
        const int turn = (ply + 1) / 2;
        const int substep = ply == 0 ? 0 : (ply & 1 ? 1 : 2);
        ThreatCell& old = reach.earliest[cell];
        if (turn < old.turn || (turn == old.turn && substep < old.substep)) {
            old.turn = static_cast<unsigned char>(turn);
            old.substep = static_cast<unsigned char>(substep);
        }
        if (reach.attack_cells.has(cell, board.n)) return;
        (void)side;
    }

    static void build_reach(const Board& board, const State& game, int side,
                            int horizon, ThreatReach& reach) {
        const int enemy = 1 - side;
        const Beam& beam = game.beam[side];
        int offset = beam.alive ? 0 : std::max(1, beam.restart);
        if (offset > horizon) return;

        const int start_pos = beam.alive ? beam.pos : board.spawn[side];
        const int start_dir = beam.alive ? beam.dir : (side == 0 ? 0 : 2);
        if (start_pos < 0 || start_pos >= board.cells || start_dir < 0 || start_dir >= 4)
            return;

        const int state_count = (horizon + 1) * MaxCells * 4;
        std::vector<unsigned char> seen(static_cast<std::size_t>(state_count), 0);
        std::vector<int> queue;
        queue.reserve(static_cast<std::size_t>(state_count));

        const auto encode = [](int turn, int pos, int dir) {
            return (turn * MaxCells + pos) * 4 + dir;
        };
        const int start = encode(offset, start_pos, start_dir);
        seen[start] = 1;
        queue.push_back(start);
        mark(reach, board, side, start_pos, 2 * offset);

        std::size_t head = 0;
        while (head < queue.size()) {
            const int encoded = queue[head++];
            const int dir = encoded & 3;
            const int packed = encoded >> 2;
            const int pos = packed % MaxCells;
            const int turn = packed / MaxCells;
            if (turn >= horizon) continue;

            for (int command : legal(dir)) {
                const Move& move = board.move[pos][command];
                if (move.first < 0) continue;

                mark(reach, board, side, move.first, 2 * turn + 1);
                if (game.trail[side].has(move.first, board.n)) continue;

                if (move.second >= 0) {
                    mark(reach, board, side, move.second, 2 * turn + 2);
                    if (game.trail[side].has(move.second, board.n)) continue;
                }
                if (move.end < 0) continue;

                // Reaching an opposing trail is an attack, not a self-cut.
                // The beam can finish this turn's remaining substep.
                if (game.trail[enemy].has(move.first, board.n) ||
                    (move.second >= 0 && game.trail[enemy].has(move.second, board.n))) {
                    const int attack_ply = game.trail[enemy].has(move.first, board.n)
                        ? 2 * turn + 1 : 2 * turn + 2;
                    reach.attack_cells.put(game.trail[enemy].has(move.first, board.n)
                                               ? move.first : move.second, board.n);
                    reach.earliest_attack_ply = std::min(reach.earliest_attack_ply, attack_ply);
                }

                const int next = encode(turn + 1, move.end, command);
                if (!seen[next]) {
                    seen[next] = 1;
                    queue.push_back(next);
                }
            }
        }
    }

public:
    ThreatDecision analyze(const Board& board, const State& game, int seat,
                           int horizon, const std::array<bool, 4>& allowed,
                           Clock::time_point deadline, int node_limit = 9000) const {
        ThreatDecision result;
        result.map.horizon = std::max(0, std::min(horizon, ThreatMaxHorizon));
        const int enemy = 1 - seat;
        result.map.manhattan_gap = manhattan(game.beam[seat].pos,
                                              game.beam[enemy].pos, board.n);

        build_reach(board, game, seat, result.map.horizon, result.map.reach[seat]);
        build_reach(board, game, enemy, result.map.horizon, result.map.reach[enemy]);

        bool meeting = false;
        for (int ply = 1; ply <= 2 * result.map.horizon; ++ply) {
            Mask& cells = result.map.meeting_cells[ply];
            for (int y = 0; y < board.n; ++y) {
                cells.row[y] = result.map.reach[seat].by_ply[ply].row[y]
                             & result.map.reach[enemy].by_ply[ply].row[y];
                meeting |= cells.row[y] != 0;
            }
        }

        for (int ply = 1; ply <= 2 * result.map.horizon; ++ply) {
            for (int y = 0; y < board.n; ++y) {
                result.map.invaded_land[seat].row[y] |=
                    result.map.reach[enemy].by_ply[ply].row[y] & game.land[seat].row[y];
                result.map.invaded_land[enemy].row[y] |=
                    result.map.reach[seat].by_ply[ply].row[y] & game.land[enemy].row[y];
            }
        }

        const bool trail_attack =
            result.map.reach[seat].earliest_attack_ply <= 2 * result.map.horizon ||
            result.map.reach[enemy].earliest_attack_ply <= 2 * result.map.horizon;
        const int close_limit = 2 * result.map.horizon + 2;
        result.map.relevant = meeting || trail_attack ||
                              result.map.manhattan_gap <= close_limit;
        result.complete = true;
        if (!result.map.relevant || !game.beam[seat].alive || result.map.horizon == 0)
            return result;

        SearchContext context{board, seat, deadline, node_limit};
        const auto own_actions = legal(game.beam[seat].dir);
        const auto enemy_actions = game.beam[enemy].alive
            ? legal(game.beam[enemy].dir) : std::array<int, 3>{-1, -1, -1};
        const int enemy_count = game.beam[enemy].alive ? 3 : 1;
        ThreatValue best = SearchContext::lowest();
        int best_action = -1;
        ThreatValue alpha = SearchContext::lowest();

        for (int action : own_actions) {
            if (!allowed[action]) continue;
            ThreatValue worst = SearchContext::highest();
            ThreatValue local_beta = SearchContext::highest();
            for (int j = 0; j < enemy_count; ++j) {
                State next = game;
                std::array<int, 2> commands{-1, -1};
                commands[seat] = action;
                commands[enemy] = enemy_actions[j];
                step(board, next, commands);

                ThreatValue candidate = context.solve(next, result.map.horizon - 1,
                                                        alpha, local_beta);
                SearchContext::add_transition(game, next, seat, candidate);
                if (threat_better(worst, candidate)) worst = candidate;

                if (!threat_better(worst, alpha)) break;
                if (threat_better(local_beta, worst)) local_beta = worst;
                if (context.aborted) break;
            }
            if (threat_better(worst, best)) {
                best = worst;
                best_action = action;
            }
            if (threat_better(best, alpha)) alpha = best;
            if (context.aborted) break;
        }

        result.nodes = context.nodes;
        result.complete = !context.aborted && best_action >= 0;
        if (!result.complete) return result;

        result.value = best;
        result.action = best_action;
        result.forced_attack = best.own_downs == 0 && best.enemy_downs > 0 &&
                               best.own_alive == 1;
        return result;
    }
};

}  // namespace s60
