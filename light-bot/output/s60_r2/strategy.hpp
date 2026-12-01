#pragma once

#include "bot_sdk.hpp"
#include "s60_engine.hpp"
#include "s60_mincut.hpp"
#include "s60_topology.hpp"
#include "s60_threat.hpp"

#include <chrono>
#include <cmath>
#include <functional>
#include <queue>
#include <string>
#include <tuple>

#ifndef S60_MODE
#define S60_MODE 60
#endif
#ifndef S60_ENABLE_ANCHORS
#define S60_ENABLE_ANCHORS 1
#endif
#ifndef S60_ENABLE_TOPOLOGY
#define S60_ENABLE_TOPOLOGY 1
#endif
#ifndef S60_ENABLE_INTERCEPT
#define S60_ENABLE_INTERCEPT 1
#endif
#ifndef S60_ENABLE_TWO_TURN_SAFETY
#define S60_ENABLE_TWO_TURN_SAFETY 0
#endif
#ifndef S60_ENABLE_STYLE
#define S60_ENABLE_STYLE 1
#endif
#ifndef S60_DIVERSE_PLANS
#define S60_DIVERSE_PLANS 1
#endif
#ifndef S60_VERIFY_FORECAST
#define S60_VERIFY_FORECAST 0
#endif

static_assert(S60_MODE >= 49 && S60_MODE <= 60, "S60_MODE must be between 49 and 60");

namespace s60 {

using Clock = std::chrono::steady_clock;
constexpr int Horizon = 62;
constexpr int Inf = 10000;

struct Walk {
    Mask ink;
    int pos = 0;
    int marks = 0;
    bool closed = false;
};

struct Plan {
    std::array<unsigned char, Horizon> commands{};
    int length = 0;
    Walk walk;
    double rank = 0;
};

struct Outcome {
    int alive = 0, cuts = 0, wins = 0;
    int floor = Inf;
};

class Planner {
public:
    Board board;
    int seat = 0;

    void build() {
        board.prepare();
        compact_map = mode == 60 && gap(board.spawn[0], board.spawn[1]) <= 16;
        if (compact_map) mode = 51;
        for (int side = 0; side < 2; ++side) {
            State start;
            start.beam[side] = {board.spawn[side], side == 0 ? 0 : 2, 0, true};
            arrival(start.beam[side], side, Horizon, static_eta[side]);
        }
    }

    int act(const State& game) {
        const auto deadline = Clock::now() + std::chrono::milliseconds(115);
        const int enemy = 1 - seat;
        const Beam& me = game.beam[seat];
        if (S60_ENABLE_STYLE && compact_map) observe_style(game);
        if (!me.alive) {
            cached.length = 0;
            return me.dir;
        }
        if (expected != me.pos || heading != me.dir || previous_turn + 1 != game.turn)
            cached.length = 0;
        previous_turn = game.turn;

        const auto results = tactics(game);
        const auto commands = legal(me.dir);

        // Only override the long-horizon territory planner when the exact
        // short-horizon adversarial search proves a safe attack in every
        // opponent reply. Incomplete searches never authorize an attack.
        if (game.beam[enemy].alive && gap(me.pos, game.beam[enemy].pos) <= 16) {
            std::array<bool, 4> threat_allowed{};
            for (int d : commands) threat_allowed[d] = true;
            ThreatAnalyzer analyzer;
            const auto threat = analyzer.analyze(
                board, game, seat, 3, threat_allowed,
                Clock::now() + std::chrono::milliseconds(14), 1200);
            if (threat.complete && threat.forced_attack && threat.action >= 0)
                return remember(threat.action);
        }
        const int remaining = board.max_turns - game.turn;
        auto rank = [&](int d) {
            const auto& r = results[d];
            if (remaining <= 1) return std::tuple{r.wins, r.floor, r.alive, r.cuts};
            return std::tuple{r.alive, r.floor, r.cuts, 0};
        };
        int fallback = commands[0];
        for (int d : commands) if (rank(d) > rank(fallback)) fallback = d;
        std::array<bool, 4> allowed{};
        int options = 0;
        for (int d : commands) {
            allowed[d] = results[d].alive == results[fallback].alive;
            options += allowed[d];
        }
        if (remaining <= 1 || options == 1 || results[fallback].alive == 0)
            return remember(fallback);
        if (S60_ENABLE_TWO_TURN_SAFETY && remaining > 2 && game.beam[enemy].alive &&
            results[fallback].alive == 3 && gap(me.pos, game.beam[enemy].pos) <= 7) {
            std::array<bool, 4> two_turn{};
            int secured = 0;
            for (int d : commands) if (allowed[d]) {
                two_turn[d] = safe_on_next_turn(game, d);
                secured += two_turn[d];
            }
            if (secured > 0 && secured < options) {
                allowed = two_turn;
                options = secured;
                int candidate = -1;
                for (int d : commands) if (allowed[d] && (candidate < 0 || rank(d) > rank(candidate)))
                    candidate = d;
                fallback = candidate;
                if (options == 1) return remember(fallback);
            }
        }

        const int ours = score(board, game.land[seat], seat);
        const int theirs = score(board, game.land[enemy], enemy);
        const int margin = ours - theirs;
        const int replies = game.beam[enemy].alive ? 3 : 1;
        for (int d : commands) {
            if (allowed[d] && game.beam[enemy].alive && results[d].cuts == replies &&
                results[d].floor >= results[fallback].floor - 5 && results[d].cuts > results[fallback].cuts)
                return remember(d);
        }

        const auto& home = game.land[seat];
        const auto& rival_home = game.land[enemy];
        int limit = std::min(remaining, remaining < 90 ? 42 : 48);
        const int separation = gap(me.pos, game.beam[enemy].pos);
        if (mode == 58 || mode == 54) limit = std::min(limit, 28);
        if (mode == 59) limit = std::min(remaining, Horizon);
        if (mode == 60 && margin < -160 && remaining > 35)
            limit = std::min(remaining, Horizon);
        if ((mode == 60 || mode == 58) && separation < 12 && margin > 80)
            limit = std::min(limit, 32);

        std::array<int, MaxCells> eta;
        arrival(game.beam[enemy], enemy, std::min(Horizon, limit + 2), eta);
        std::array<Mask, Horizon + 1> risk{};
        for (int p = 0; p < board.cells; ++p)
            if (eta[p] <= limit) risk[eta[p]].put(p, board.n);
        for (int t = 1; t <= limit; ++t)
            for (int y = 0; y < board.n; ++y) risk[t].row[y] |= risk[t - 1].row[y];

        Walk start{game.trail[seat], me.pos, game.trail[seat].count(board.n), false};
        Plan old = cached;
        bool cached_safe = false;
        if (old.length && old.length <= limit && allowed[old.commands[0]]) {
            Walk check = start;
            for (int i = 0; i < old.length; ++i) {
                if (!advance(check, old.commands[i], home)) { old.length = 0; break; }
                if (check.closed) {
                    old.length = i + 1;
                    old.walk = check;
                    cached_safe = !overlap(check.ink, risk[old.length], board.n);
                    break;
                }
                if (i + 1 == old.length) old.length = 0;
            }
        } else old.length = 0;

        const int immediate = results[fallback].floor - margin;
        if (S60_ENABLE_INTERCEPT && (mode == 55 || mode == 56 ||
                                     (mode == 60 && margin >= -15))
            && game.beam[enemy].alive && game.trail[enemy].count(board.n) >= 7
            && immediate < 18 && separation <= 22) {
            const int cut = intercept(game, allowed, eta, risk, limit, deadline);
            if (cut >= 0) return remember(cut);
        }
        if (old.length && cached_safe && immediate < 12 && remaining > 50)
            return remember(old.commands[0], &old);

        const auto& strategic = goals(game, eta, deadline);
        const double caution = safety_weight(separation, margin, remaining);
        auto assess = [&](const Plan& p) {
            const auto gain = claim(board, home, p.walk.ink);
            Mask after = home, foe = rival_home;
            for (int y = 0; y < board.n; ++y) {
                after.row[y] |= gain.row[y];
                foe.row[y] &= ~gain.row[y];
            }
            const int delta = score(board, after, seat) - score(board, foe, enemy) - margin;
            const int exposed = overlap(p.walk.ink, risk[p.length], board.n);
            const int early = overlap(p.walk.ink, risk[std::max(0, p.length - 4)], board.n);
            if (delta <= 0) return -8.0 - 0.10 * p.length;
            double value = delta * efficiency(p.length, exposed, early, caution, remaining);
            if (strategic_enabled() && remaining >= 40) {
                const int improved = overlap(gain, strategic, board.n);
                const auto future = std::min(2.8, 0.10 * improved);
                value += future / (1.0 + 0.45 * exposed);
                if (invasion_focus() || mode == 57)
                    value += 0.06 * std::min(32, overlap(gain, rival_home, board.n));
                if (mode == 54 || mode == 56)
                    value += frontier_connection(gain, after, strategic, eta, p.length, exposed);
            }
            if (remaining <= 75 && margin < 0 && margin + delta > 0)
                value += 1.7 / (1.0 + exposed);
            value += 0.12 * (results[p.commands[0]].floor - results[fallback].floor);
            if (p.walk.pos >= 0 && !after.has(p.walk.pos, board.n) && eta[p.walk.pos] <= p.length + 1)
                value -= 3.5;
            return value - 0.033 * early;
        };

        Plan best;
        double best_value = -1e30;
        if (old.length) {
            best = old;
            best_value = assess(old) + 0.24;
        }
        auto plans = routes(game, start, allowed, risk, strategic, caution, remaining, limit, deadline);
        if (mode == 54 || mode == 57) {
            auto bent = bent_routes(game, start, allowed, strategic, risk, limit, deadline);
            plans.insert(plans.end(), bent.begin(), bent.end());
        }
        std::vector<std::pair<double, const Plan*>> others;
        for (const auto& p : plans) {
            if (Clock::now() >= deadline) break;
            const double value = assess(p);
            if (value > best_value) {
                best = p;
                best_value = value;
            }
            if (S60_VERIFY_FORECAST && value > 0) others.emplace_back(value, &p);
        }
        const double instant = immediate / (remaining <= 16 ? 3.0 : 5.0);
        if (immediate > 0 && instant > best_value + 0.20) return remember(fallback);
        if (best.length && best_value > 0) {
            if (!S60_VERIFY_FORECAST || verify_plan(game, best, deadline))
                return remember(best.commands[0], &best);
            std::stable_sort(others.begin(), others.end(), [](const auto& a, const auto& b) {
                return a.first > b.first;
            });
            int tries = 0;
            for (const auto& proposed : others) {
                const Plan& plan = *proposed.second;
                if (++tries > 8 || Clock::now() >= deadline) break;
                if (plan.length == best.length && plan.commands == best.commands) continue;
                if (immediate > 0 && instant > proposed.first + 0.20) return remember(fallback);
                if (verify_plan(game, plan, deadline)) return remember(plan.commands[0], &plan);
            }
            if (immediate > 0) return remember(fallback);
        }

        const int retreat = return_path(game, start, allowed, eta, risk, limit, deadline);
        return remember(retreat >= 0 ? retreat : fallback);
    }

private:
    int mode = S60_MODE;
    bool compact_map = false, opponent_live = false, seen_long_route = false;
    int last_enemy_marks = 0, short_closures = 0;
    std::array<std::array<int, MaxCells>, 2> static_eta{};
    int expected = -1, heading = -1, previous_turn = -2;
    Plan cached;
    Mask strategic_cache;
    int strategic_turn = -1000;

    void observe_style(const State& g) {
        const int rival = 1 - seat;
        const auto& foe = g.beam[rival];
        const int marks = g.trail[rival].count(board.n);
        seen_long_route |= marks >= 17;
        if (foe.alive && opponent_live && last_enemy_marks >= 3 &&
            last_enemy_marks <= 12 && marks <= 1) ++short_closures;
        opponent_live = foe.alive;
        last_enemy_marks = marks;
        const int chosen = !seen_long_route && short_closures >= 2 ? 60 : 51;
        if (chosen != mode) {
            mode = chosen;
            strategic_turn = -1000;
        }
    }

    int gap(int a, int b) const {
        return std::abs(a % board.n - b % board.n) + std::abs(a / board.n - b / board.n);
    }

    int remember(int d, const Plan* plan = nullptr) {
        if (plan) {
            cached = *plan;
            --cached.length;
            std::move(cached.commands.begin() + 1, cached.commands.begin() + 1 + cached.length,
                      cached.commands.begin());
        } else cached.length = 0;
        expected = last_position >= 0 ? board.move[last_position][d].end : -1;
        heading = d;
        return d;
    }

    int last_position = -1;

    static auto metrics(const Board& b, const State& g, int side) {
        return std::tuple{score(b, g.land[side], side), g.lead[side], -g.time_us[side]};
    }

    std::array<Outcome, 4> tactics(const State& game) {
        last_position = game.beam[seat].pos;
        const int rival = 1 - seat;
        const auto replies = legal(game.beam[rival].dir);
        const int count = game.beam[rival].alive ? 3 : 1;
        std::array<Outcome, 4> all{};
        for (int d : legal(game.beam[seat].dir)) {
            for (int i = 0; i < count; ++i) {
                auto next = game;
                std::array<int, 2> dir{};
                dir[seat] = d;
                dir[rival] = replies[i];
                step(board, next, dir);
                auto& row = all[d];
                row.alive += next.beam[seat].alive;
                row.cuts += game.beam[rival].alive && !next.beam[rival].alive;
                row.floor = std::min(row.floor, score(board, next.land[seat], seat)
                                                  - score(board, next.land[rival], rival));
                row.wins += metrics(board, next, seat) > metrics(board, next, rival);
            }
        }
        return all;
    }

    bool safe_on_next_turn(const State& g, int first) const {
        const int foe = 1 - seat;
        for (int reply : legal(g.beam[foe].dir)) {
            std::array<int, 2> cmd;
            cmd[seat] = first;
            cmd[foe] = reply;
            auto after = g;
            step(board, after, cmd);
            if (!after.beam[seat].alive) return false;
            bool escape = false;
            for (int d : legal(after.beam[seat].dir)) {
                bool every_reply = true;
                const auto replies = legal(after.beam[foe].dir);
                const int count = after.beam[foe].alive ? 3 : 1;
                cmd[seat] = d;
                for (int i = 0; i < count; ++i) {
                    cmd[foe] = replies[i];
                    auto forecast = after;
                    step(board, forecast, cmd);
                    if (!forecast.beam[seat].alive) {
                        every_reply = false;
                        break;
                    }
                }
                if (every_reply) {
                    escape = true;
                    break;
                }
            }
            if (!escape) return false;
        }
        return true;
    }

    void arrival(const Beam& beam, int side, int cap, std::array<int, MaxCells>& eta) const {
        eta.fill(Inf);
        const int offset = beam.alive ? 0 : beam.restart;
        if (offset > cap) return;
        const int pos = beam.alive ? beam.pos : board.spawn[side];
        const int dir = beam.alive ? beam.dir : (side == 0 ? 0 : 2);
        std::array<int, MaxCells * 4> depth;
        depth.fill(-1);
        std::array<int, MaxCells * 4> queue{};
        int first = 0, last = 0;
        queue[last++] = 4 * pos + dir;
        depth[4 * pos + dir] = offset;
        eta[pos] = offset;
        while (first < last) {
            const int state = queue[first++];
            const int p = state / 4;
            const int t = depth[state] + 1;
            if (t > cap) continue;
            for (int command : legal(state % 4)) {
                const Move& move = board.move[p][command];
                if (move.first >= 0) eta[move.first] = std::min(eta[move.first], t);
                if (move.second >= 0) eta[move.second] = std::min(eta[move.second], t);
                if (move.end < 0) continue;
                const int next = 4 * move.end + command;
                if (depth[next] >= 0) continue;
                depth[next] = t;
                queue[last++] = next;
            }
        }
    }

    bool advance(Walk& w, int dir, const Mask& home) const {
        const auto& m = board.move[w.pos][dir];
        if (m.end < 0) return false;
        for (int p : {m.first, m.second}) {
            if (p < 0) break;
            if (w.ink.has(p, board.n)) return false;
            if (home.has(p, board.n)) {
                if (w.marks) {
                    w.closed = true;
                    break;
                }
            } else {
                w.ink.put(p, board.n);
                ++w.marks;
            }
        }
        w.pos = m.end;
        return true;
    }

    double frontier_connection(const Mask& claim, const Mask& home, const Mask& goals,
                               const std::array<int, MaxCells>& eta, int turns, int exposed) const {
        int exits = 0, sectors = 0;
        for (int y = 0; y < board.n; ++y) {
            auto cells = claim.row[y];
            while (cells) {
                const int x = first_bit(cells);
                cells &= cells - 1;
                const int p = y * board.n + x;
                if (eta[p] <= turns + 2) continue;
                for (int nd : board.adjacent[p]) {
                    if (nd < 0 || home.has(nd, board.n) || !goals.has(nd, board.n)) continue;
                    ++exits;
                    const int quadrant = 2 * (nd / board.n >= board.n / 2) + (nd % board.n >= board.n / 2);
                    sectors |= 1 << quadrant;
                }
            }
        }
        const double two_fronts = pop(sectors) >= 2 ? (mode == 56 ? 1.55 : 0.40) : 0.0;
        return (std::min(1.90, 0.17 * exits) + two_fronts) / (1.0 + 0.5 * exposed);
    }

    bool verify_plan(const State& g, const Plan& plan, Clock::time_point deadline) const {
        const int enemy = 1 - seat;
        auto forecast = g;
        const int initial = score(board, g.land[seat], seat);
        for (int i = 0; i < plan.length && Clock::now() < deadline; ++i) {
            std::array<int, 2> dir{};
            const auto& rival = forecast.beam[enemy];
            dir[seat] = plan.commands[i];
            dir[enemy] = rival.dir;
            if (rival.alive) {
                for (int d : legal(rival.dir)) {
                    const auto& move = board.move[rival.pos][d];
                    if (move.end < 0 || forecast.trail[enemy].has(move.first, board.n) ||
                        (move.second >= 0 && forecast.trail[enemy].has(move.second, board.n))) continue;
                    dir[enemy] = d;
                    break;
                }
            }
            step(board, forecast, dir);
            if (!forecast.beam[seat].alive) return false;
            if (i + 1 == plan.length)
                return score(board, forecast.land[seat], seat) > initial;
        }
        return false;
    }

    std::vector<Plan> bent_routes(const State& g, const Walk& start, const std::array<bool,4>& allowed,
                                 const Mask& goals, const std::array<Mask,Horizon+1>& risk, int limit,
                                 Clock::time_point deadline) const {
        struct Branch { Plan plan; int dir; };
        std::vector<Branch> beam;
        std::vector<Plan> result;
        beam.push_back({Plan{}, g.beam[seat].dir});
        beam.back().plan.walk = start;
        const auto& home = g.land[seat];
        for (int t = 1; t <= std::min(17, limit) && Clock::now() < deadline; ++t) {
            std::vector<Branch> next;
            std::array<int, MaxCells * 4> visits{};
            for (const auto& branch : beam) for (int dir : legal(branch.dir)) {
                if (t == 1 && !allowed[dir]) continue;
                auto plan = branch.plan;
                if (!advance(plan.walk, dir, home)) continue;
                plan.commands[t - 1] = dir;
                plan.length = t;
                const int p = plan.walk.pos;
                if (plan.walk.closed) {
                    result.push_back(plan);
                    continue;
                }
                if (++visits[4 * p + dir] > 4) continue;
                const int exposed = overlap(plan.walk.ink, risk[t], board.n);
                const int progress = overlap(plan.walk.ink, goals, board.n);
                plan.rank = std::min(plan.walk.marks, 9) + 0.55 * progress - 3.3 * exposed;
                for (int q : board.adjacent[p]) {
                    if (q >= 0 && home.has(q, board.n)) plan.rank += 2.25;
                }
                next.push_back({plan, dir});
            }
            const auto keep = std::min<std::size_t>(next.size(), 36);
            std::partial_sort(next.begin(), next.begin() + keep, next.end(),
                              [](const Branch& a, const Branch& b){ return a.plan.rank > b.plan.rank; });
            next.resize(keep);
            beam.swap(next);
            if (beam.empty() || result.size() >= 100) break;
        }
        return result;
    }

    bool strategic_enabled() const {
        return S60_ENABLE_ANCHORS && mode != 55 && mode != 59;
    }

    bool invasion_focus() const {
        return mode == 51;
    }

    double safety_weight(int gap, int margin, int remaining) const {
        if (mode == 58) return 1.05;
        if (remaining <= 75 && margin < 0) return 0.19;
        if (margin < -130) return 0.32;
        if (gap < 13) return 0.67;
        return 0.46;
    }

    static double efficiency(int time, int risk, int early, double caution, int remaining) {
        double scale = 1.0 / (time + 6) + 0.012;
        if (remaining <= 85) scale += 1.0 / std::max(15, remaining / 2);
        return scale / (1.0 + caution * (risk + 0.52 * early));
    }

    const Mask& goals(const State& g, const std::array<int, MaxCells>& eta, Clock::time_point deadline) {
        if (!strategic_enabled() || g.turn - strategic_turn < 12) return strategic_cache;
        strategic_turn = g.turn;
        strategic_cache = {};
        const auto& home = g.land[seat];
        const auto& enemy = g.land[1 - seat];
        std::vector<unsigned char> blocked(board.cells), capturable(board.cells);
        std::vector<int> values(board.cells), costs(board.cells);
        std::vector<std::pair<int, int>> best;
        for (int p = 0; p < board.cells; ++p) {
            blocked[p] = home.has(p, board.n) || g.trail[seat].has(p, board.n);
            capturable[p] = board.capturable.has(p, board.n);
            values[p] = (board.tile[p] == '*' ? 3 : 1) * (enemy.has(p, board.n) ? 2 : 1);
            if (capturable[p] && !blocked[p]) {
                costs[p] = 3 + gap(g.beam[seat].pos, p) / 4 + (eta[p] < 6 ? 5 : 0);
            }
        }
        const bool tarjan = S60_ENABLE_TOPOLOGY && (mode == 52 || mode == 53 ||
                                                   mode == 60);
        const bool mincut = S60_ENABLE_TOPOLOGY && (mode == 53 ||
                                                   mode == 60);
        std::vector<int> topology(board.cells);
        if (tarjan) topology = outside_cut_gains(board.n, blocked, capturable, values);

        int dragon = -1, dragon_value = -1;
        for (int p = 0; p < board.cells; ++p) {
            if (!costs[p]) continue;
            const int a = static_eta[seat][p], b = static_eta[1 - seat][p];
            const int ahead = 18 - std::abs(a - b);
            int local = 0;
            // Aim at cells that make a useful landing point for the next loop.
            for (int y = std::max(0, p / board.n - 2); y <= std::min(board.n - 1, p / board.n + 2); ++y)
                for (int x = std::max(0, p % board.n - 2); x <= std::min(board.n - 1, p % board.n + 2); ++x) {
                    const int q = y * board.n + x;
                    if (!blocked[q] && capturable[q]) local += values[q];
                }
            int value = local + (board.tile[p] == '*' ? 6 : 0);
            if (mode == 49 || mode == 60) value += std::max(0, ahead);
            if (mode == 50) value += std::max(0, ahead) + std::min(20, eta[p] / 2);
            if (tarjan) value += std::min(180, (mode == 52 ? 6 : 3) * topology[p]);
            if ((invasion_focus() || mode == 57) && enemy.has(p, board.n)) value += 30;
            if (mode == 54 || mode == 58) value -= 2 * gap(g.beam[seat].pos, p);
            if (mode == 56) value += gap(board.spawn[seat], p) / 2;
            best.emplace_back(value, p);
            if (enemy.has(p, board.n) && local - costs[p] > dragon_value) {
                dragon = p;
                dragon_value = local - costs[p];
            }
        }
        const auto num = std::min<std::size_t>(best.size(), 150);
        std::partial_sort(best.begin(), best.begin() + num, best.end(), std::greater<>());
        for (std::size_t i = 0; i < num; ++i) strategic_cache.put(best[i].second, board.n);

        if (mincut && dragon >= 0 && g.turn > 40 && (g.turn % 24 < 12) && Clock::now() < deadline) {
            std::vector<int> target;
            for (int p = 0; p < board.cells; ++p)
                if (enemy.has(p, board.n) && capturable[p] && gap(p, dragon) <= 3) target.push_back(p);
            const auto bound = std::min(deadline, Clock::now() + std::chrono::milliseconds(3));
            for (int p : minimum_vertex_cut(board.n, blocked, costs, target, bound))
                strategic_cache.put(p, board.n);
        }
        return strategic_cache;
    }

    struct Box {
        int x0, y0, x1, y1;
        void include(int p, int n) {
            int x = p % n, y = p / n;
            x0 = std::min(x0, x); x1 = std::max(x1, x);
            y0 = std::min(y0, y); y1 = std::max(y1, y);
        }
    };

    std::vector<Plan> routes(const State& game, const Walk& start, const std::array<bool, 4>& allowed,
                             const std::array<Mask, Horizon + 1>& risk, const Mask& goals,
                             double caution, int remaining, int limit, Clock::time_point deadline) const {
        const int n = board.n;
        const auto& home = game.land[seat];
        const auto& enemy = game.land[1 - seat];
        std::array<std::array<int, MaxSize + 1>, MaxSize + 1> prefix{};
        Box initial{start.pos % n, start.pos / n, start.pos % n, start.pos / n};
        for (int y = 0; y < n; ++y) {
            int acc = 0;
            for (int x = 0; x < n; ++x) {
                const int p = y * n + x;
                if (start.ink.has(p, n)) initial.include(p, n);
                if (board.capturable.has(p, n) && !home.has(p, n)) {
                    acc += (board.tile[p] == '*' ? 3 : 1) * (enemy.has(p, n) ? 2 : 1);
                    acc += goals.has(p, n);
                }
                prefix[y + 1][x + 1] = prefix[y][x + 1] + acc;
            }
        }

        std::array<std::vector<Plan>, 4> best;
        std::array<std::array<std::vector<Plan>, 3>, 4> by_length;
        auto worse_first = [](const Plan& a, const Plan& b) { return a.rank > b.rank; };
        auto consider = [&](const Walk& w, Box box, std::array<int, 4> dirs,
                            std::array<int, 4> len, int turns) {
            box.include(w.pos, n);
            const int rough_gain = prefix[box.y1 + 1][box.x1 + 1] - prefix[box.y1 + 1][box.x0]
                                 - prefix[box.y0][box.x1 + 1] + prefix[box.y0][box.x0];
            const int exposed = overlap(w.ink, risk[turns], n);
            const int early = overlap(w.ink, risk[std::max(0, turns - 4)], n);
            const double rank = (rough_gain + 0.20 * w.marks) *
                                efficiency(turns, exposed, early, caution, remaining);
            auto& heap = best[dirs[0]];
            constexpr std::size_t Keep = 28, LengthKeep = 8;
            const int bucket = turns <= 10 ? 0 : (turns <= 21 ? 1 : 2);
            auto& extra = by_length[dirs[0]][bucket];
            const bool main_slot = heap.size() < Keep || rank > heap.front().rank;
            const bool extra_slot = S60_DIVERSE_PLANS &&
                (extra.size() < LengthKeep || rank > extra.front().rank);
            if (!main_slot && !extra_slot) return;
            Plan plan;
            plan.walk = w;
            plan.length = turns;
            plan.rank = rank;
            int offset = 0;
            for (int i = 0; i < 4; ++i) {
                std::fill_n(plan.commands.begin() + offset, len[i], dirs[i]);
                offset += len[i];
            }
            auto insert = [&](auto& target, std::size_t capacity) {
                if (target.size() == capacity) {
                    std::pop_heap(target.begin(), target.end(), worse_first);
                    target.pop_back();
                }
                target.push_back(plan);
                std::push_heap(target.begin(), target.end(), worse_first);
            };
            if (main_slot) insert(heap, Keep);
            if (extra_slot) insert(extra, LengthKeep);
        };

        int nodes = 0;
        bool stop = false;
        auto budget = [&] {
            ++nodes;
            return nodes <= 112000 && (nodes % 192 != 0 || Clock::now() < deadline);
        };
        const auto headings = legal(game.beam[seat].dir);
        std::array<Walk, 4> first;
        for (int d : headings) first[d] = start;
        auto lengths = [](int t) { return t <= 11 || t % 2 == 0 || t == 15; };
        for (int a = 1; a <= std::min(25, limit) && !stop; ++a) {
            for (int d : headings) {
                if (!allowed[d] || first[d].pos < 0 || first[d].closed) continue;
                Walk& u = first[d];
                if (!advance(u, d, home)) { u.pos = -1; continue; }
                Box a_box = initial;
                a_box.include(u.pos, n);
                if (u.closed) { consider(u, a_box, {d,0,0,0}, {a,0,0,0}, a); continue; }
                if (!lengths(a)) continue;
                for (int s : {(d + 1) % 4, (d + 3) % 4}) {
                    Walk v = u;
                    for (int b = 1; b <= std::min(25, limit - a); ++b) {
                        if (!budget()) { stop = true; break; }
                        if (!advance(v, s, home)) break;
                        Box b_box = a_box;
                        b_box.include(v.pos, n);
                        if (v.closed) { consider(v,b_box,{d,s,0,0},{a,b,0,0},a+b); break; }
                        if (!lengths(b)) continue;
                        const int back = d ^ 2;
                        Walk w = v;
                        for (int c = 1; c <= std::min(25, limit - a - b); ++c) {
                            if (!budget()) { stop = true; break; }
                            if (!advance(w, back, home)) break;
                            Box c_box = b_box;
                            c_box.include(w.pos, n);
                            if (w.closed) { consider(w,c_box,{d,s,back,0},{a,b,c,0},a+b+c); break; }
                            const int tail = limit - a - b - c;
                            if (tail <= 0) continue;
                            for (int last : {s ^ 2, s}) {
                                if (!has_home_ray(w.pos, last, home)) continue;
                                Walk z = w;
                                for (int e = 1; e <= tail; ++e) {
                                    if (!budget()) { stop = true; break; }
                                    if (!advance(z, last, home)) break;
                                    if (z.closed) { consider(z,c_box,{d,s,back,last},{a,b,c,e},a+b+c+e); break; }
                                }
                            }
                            if (stop) break;
                        }
                        if (stop) break;
                    }
                    if (stop) break;
                }
                if (stop) break;
            }
        }
        std::vector<Plan> out;
        for (auto& heap : best) out.insert(out.end(), heap.begin(), heap.end());
        if (S60_DIVERSE_PLANS) {
            for (const auto& group : by_length) for (const auto& heap : group) for (const auto& plan : heap) {
                const bool duplicate = std::any_of(out.begin(), out.end(), [&](const Plan& other) {
                    return plan.length == other.length && plan.commands == other.commands;
                });
                if (!duplicate) out.push_back(plan);
            }
        }
        std::sort(out.begin(), out.end(), worse_first);
        return out;
    }

    bool has_home_ray(int pos, int dir, const Mask& home) const {
        const int x = pos % board.n, y = pos / board.n;
        if (dir == 1) return (home.row[y] >> (x + 1)) != 0;
        if (dir == 3) return (home.row[y] & ((std::uint64_t(1) << x) - 1)) != 0;
        for (int yy = y + DeltaY[dir]; yy >= 0 && yy < board.n; yy += DeltaY[dir])
            if ((home.row[yy] >> x) & 1) return true;
        return false;
    }

    struct Node { Walk w; int dir, root, time; };

    int return_path(const State& g, const Walk& start, const std::array<bool, 4>& allowed,
                    const std::array<int, MaxCells>& eta, const std::array<Mask, Horizon + 1>& risk,
                    int limit, Clock::time_point deadline) const {
        const auto& home = g.land[seat];
        std::vector<Node> queue;
        queue.reserve(1100);
        for (int d : legal(g.beam[seat].dir)) if (allowed[d]) queue.push_back({start,d,d,1});
        std::array<bool, MaxCells * 4> seen{};
        int best_dir = -1;
        int best = -Inf;
        for (std::size_t i = 0; i < queue.size() && i < 650 && Clock::now() < deadline; ++i) {
            auto node = queue[i];
            if (!advance(node.w, node.dir, home)) continue;
            const int p = node.w.pos;
            const bool friendly = home.has(p, board.n);
            const int exposed = overlap(node.w.ink, risk[node.time], board.n);
            if (node.w.closed) {
                const int value = 100 - node.time - 9 * exposed + (friendly ? 0 : -3);
                if (value > best) { best = value; best_dir = node.root; }
                if (!exposed && friendly) break;
                continue;
            }
            int value = -node.time - (friendly ? 0 : 12) - 6 * exposed + std::min(8, eta[p]);
            if (!start.marks && friendly) {
                for (int q : board.adjacent[p])
                    if (q >= 0 && board.capturable.has(q, board.n) && !home.has(q, board.n)) value += 3;
            }
            if (value > best) { best = value; best_dir = node.root; }
            const int key = 4 * p + node.dir;
            if (seen[key] || node.time >= std::min(13, limit)) continue;
            seen[key] = true;
            for (int d : legal(node.dir)) queue.push_back({node.w,d,node.root,node.time+1});
        }
        return best_dir;
    }

    int intercept(const State& g, const std::array<bool, 4>& allowed,
                  const std::array<int, MaxCells>& eta, const std::array<Mask, Horizon + 1>& risk,
                  int limit, Clock::time_point deadline) const {
        const auto& home = g.land[seat];
        const auto& enemy = g.land[1 - seat];
        const auto& ink = g.trail[1 - seat];
        const int n = board.n;
        int earliest = Inf;
        for (int p = 0; p < board.cells; ++p) if (enemy.has(p, n)) earliest = std::min(earliest, eta[p]);
        const int bound = std::min({limit, 7, earliest - 1});
        if (bound < 1) return -1;
        const int origin = g.beam[seat].pos;
        std::vector<std::tuple<int, int, int, int>> queue;
        for (int d : legal(g.beam[seat].dir)) if (allowed[d]) queue.emplace_back(origin, d, d, 1);
        std::array<bool, MaxCells * 4> seen{};
        for (std::size_t i = 0; i < queue.size() && i < 260 && Clock::now() < deadline; ++i) {
            const auto [pos, dir, root, time] = queue[i];
            const auto& m = board.move[pos][dir];
            if (m.end < 0) continue;
            if (g.trail[seat].has(m.first, n) || (m.second >= 0 && g.trail[seat].has(m.second, n))) continue;
            const bool first_friendly = home.has(m.first, n);
            const bool second_friendly = m.second < 0 || home.has(m.second, n);
            const bool cut = ink.has(m.first, n) || (m.second >= 0 && ink.has(m.second, n));
            if (cut && first_friendly && (second_friendly || !risk[time].has(m.end, n))) return root;
            const int key = 4 * m.end + dir;
            if (!first_friendly || !second_friendly || time >= bound || seen[key]) continue;
            seen[key] = true;
            for (int d : legal(dir)) queue.emplace_back(m.end, d, root, time + 1);
        }
        return -1;
    }
};

}  // namespace s60

class Strategy {
public:
    explicit Strategy(const bot_sdk::InitState& init) {
        auto& board = planner_.board;
        planner_.seat = init.seat;
        board.n = init.map.size();
        board.max_turns = init.max_turns;
        if (board.n < 1 || board.n > s60::MaxSize) return;
        valid_ = true;
        const auto& terrain = init.map.terrain();
        const auto& spawn = init.map.calib();
        for (int i = 0; i < 2; ++i) board.spawn[i] = spawn[i].y * board.n + spawn[i].x;
        for (int y = 0; y < board.n; ++y) for (int x = 0; x < board.n; ++x) {
            const int k = y * board.n + x;
            board.tile[k] = terrain[y][x];
            board.steps[k] = init.map.move_steps(x, y);
        }
        planner_.build();
    }

    std::string act(const bot_sdk::TurnState& state) {
        if (!valid_) return std::string(1, state.beams[planner_.seat].dir);
        const int n = planner_.board.n;
        s60::State game;
        game.turn = state.turn - 1;
        for (int i = 0; i < 2; ++i) {
            const auto& b = state.beams[i];
            game.beam[i] = {b.y * n + b.x, s60::direction(b.dir), b.restart_in, b.alive};
            game.lead[i] = state.lead_turns[i];
            game.time_us[i] = state.time_us[i];
        }
        for (int y = 0; y < n; ++y) for (int x = 0; x < n; ++x) {
            const char side = state.owner[y][x], ink = state.contour[y][x];
            if (side == '0' || side == '1') game.land[side - '0'].put(y * n + x, n);
            if (ink == '0' || ink == '1') game.trail[ink - '0'].put(y * n + x, n);
        }
        return std::string(1, s60::Directions[planner_.act(game)]);
    }

private:
    s60::Planner planner_;
    bool valid_ = false;
};
