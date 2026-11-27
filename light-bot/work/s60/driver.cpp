#include "bot_sdk.hpp"
#include S60_STRATEGY_HEADER

#include <chrono>
#include <exception>
#include <iomanip>
#include <iostream>

int main() {
    std::cin.tie(nullptr);
    std::ios::sync_with_stdio(false);
    try {
        int size{}, seat{}, max_turns{};
        if (!(std::cin >> size >> seat >> max_turns)) {
            return 1;
        }
        std::vector<std::string> terrain(size);
        for (auto& row : terrain) {
            std::cin >> row;
        }
        std::array<bot_sdk::Point, 2> calib{};
        for (auto& point : calib) {
            std::cin >> point.x >> point.y;
        }
        int zone_count{};
        std::cin >> zone_count;
        std::vector<bot_sdk::BoostZone> zones(zone_count);
        for (auto& zone : zones) {
            int cell_count{};
            std::cin >> zone.marker.x >> zone.marker.y >> cell_count;
            zone.cells.resize(cell_count);
            for (auto& cell : zone.cells) {
                std::cin >> cell.x >> cell.y;
            }
        }
        if (!std::cin) {
            return 1;
        }
        const bot_sdk::InitState init{seat, max_turns,
                                      bot_sdk::GameMap{std::move(terrain), calib, std::move(zones)}};
        Strategy strategy(init);
        bot_sdk::TurnState state{};
        state.owner.resize(size);
        state.contour.resize(size);
        std::cout << "ready\n" << std::flush;
        std::cout << std::fixed << std::setprecision(3);
        while (std::cin >> state.turn && state.turn != 0) {
            std::cin >> state.score[0] >> state.score[1]
                     >> state.lead_turns[0] >> state.lead_turns[1]
                     >> state.time_us[0] >> state.time_us[1];
            for (int i = 0; i < 2; ++i) {
                auto& beam = state.beams[i];
                beam.seat = i;
                std::cin >> beam.x >> beam.y >> beam.dir >> beam.alive >> beam.speed >> beam.restart_in;
            }
            for (auto& row : state.owner) {
                std::cin >> row;
            }
            for (auto& row : state.contour) {
                std::cin >> row;
            }
            if (!std::cin) {
                return 1;
            }
            const auto start = std::chrono::steady_clock::now();
            const std::string direction = strategy.act(state);
            const auto end = std::chrono::steady_clock::now();
            const auto us = std::chrono::duration<double, std::micro>(end - start).count();
            std::cout << direction << ' ' << us << '\n' << std::flush;
        }
    } catch (const std::exception& err) {
        std::cerr << err.what() << '\n';
        return 1;
    }
    return 0;
}
