#include S60_ENGINE_HEADER

#include <array>
#include <iostream>
#include <string>

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    s60::Board board;
    int seat{};
    if (!(std::cin >> board.n >> seat >> board.max_turns)) {
        return 1;
    }
    if (board.n < 1 || board.n > s60::MaxSize) {
        return 1;
    }
    board.steps.fill(1);
    const int size = board.n;
    const int area = size * size;
    std::string row;
    for (int y = 0; y < size; ++y) {
        std::cin >> row;
        for (int x = 0; x < size; ++x) board.tile[y * size + x] = row[x];
    }
    for (auto& spawn : board.spawn) {
        int x{}, y{};
        std::cin >> x >> y;
        spawn = y * size + x;
    }
    int zones{};
    std::cin >> zones;
    for (int z = 0; z < zones; ++z) {
        int marker_x{}, marker_y{}, cells{};
        std::cin >> marker_x >> marker_y >> cells;
        for (int i = 0; i < cells; ++i) {
            int x{}, y{};
            std::cin >> x >> y;
            board.steps[y * size + x] = 2;
        }
    }
    board.prepare();
    std::cout << "ready\n" << std::flush;
    int turn{};
    while (std::cin >> turn && turn != 0) {
        s60::State game;
        game.turn = turn - 1;
        int input_a{}, input_b{};
        std::cin >> input_a >> input_b >> game.lead[0] >> game.lead[1]
                 >> game.time_us[0] >> game.time_us[1];
        if (!std::cin) return 1;
        for (auto& beam : game.beam) {
            int x{}, y{}, speed{};
            char dir{};
            std::cin >> x >> y >> dir >> beam.alive >> speed >> beam.restart;
            beam.pos = y * size + x;
            beam.dir = s60::direction(dir);
        }
        for (auto* layer : {&game.land, &game.trail}) {
            for (int y = 0; y < size; ++y) {
                std::cin >> row;
                for (int x = 0; x < size; ++x) {
                    if (row[x] == '0' || row[x] == '1') {
                        (*layer)[row[x] - '0'].put(y * size + x, size);
                    }
                }
            }
        }
        std::array<int, 2> input_scores{
            s60::score(board, game.land[0], 0), s60::score(board, game.land[1], 1)};
        if (input_scores[0] != input_a || input_scores[1] != input_b) {
            std::cout << "score_mismatch " << input_scores[0] << ' ' << input_scores[1] << '\n' << std::flush;
            continue;
        }
        std::array<int, 2> cmds{};
        for (auto& cmd : cmds) {
            char dir{};
            std::cin >> dir;
            cmd = s60::direction(dir);
        }
        if (!std::cin) return 1;
        s60::step(board, game, cmds);
        std::cout << game.turn << ' ' << s60::score(board, game.land[0], 0) << ' '
                  << s60::score(board, game.land[1], 1) << ' ' << game.lead[0] << ' '
                  << game.lead[1];
        for (const auto& beam : game.beam) {
            std::cout << ' ' << beam.pos << ' ' << s60::Directions[beam.dir] << ' '
                      << beam.alive << ' ' << beam.restart;
        }
        for (const auto* layer : {&game.land, &game.trail}) {
            std::cout << ' ';
            for (int k = 0; k < area; ++k) {
                const bool a = (*layer)[0].has(k, size), b = (*layer)[1].has(k, size);
                std::cout << (a && b ? 'X' : a ? '0' : b ? '1' : '.');
            }
        }
        std::cout << '\n' << std::flush;
    }
    return 0;
}
