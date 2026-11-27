#ifndef S60_PRAC_BOT_SDK_HPP
#define S60_PRAC_BOT_SDK_HPP

#include <array>
#include <string>
#include <utility>
#include <vector>

namespace bot_sdk {

struct Point {
    int x{};
    int y{};
};

struct BoostZone {
    Point marker{};
    std::vector<Point> cells;
};

class GameMap {
public:
    GameMap() = default;

    GameMap(std::vector<std::string> terrain, std::array<Point, 2> calib,
            std::vector<BoostZone> zones)
        : terrain_(std::move(terrain)), calib_(calib), zones_(std::move(zones)),
          speeds_(terrain_.size() * terrain_.size(), 1) {
        for (const auto& zone : zones_) {
            for (const auto& cell : zone.cells) {
                if (in_bounds(cell.x, cell.y)) {
                    speeds_[cell.y * size() + cell.x] = 2;
                }
            }
        }
    }

    const std::string& id() const { return id_; }
    const std::string& stage() const { return stage_; }
    int size() const { return static_cast<int>(terrain_.size()); }
    const std::vector<std::string>& terrain() const { return terrain_; }
    const std::array<Point, 2>& calib() const { return calib_; }
    const std::vector<BoostZone>& boost_zones() const { return zones_; }
    int move_steps(int x, int y) const {
        return in_bounds(x, y) ? speeds_[y * size() + x] : 1;
    }

private:
    bool in_bounds(int x, int y) const { return x >= 0 && y >= 0 && x < size() && y < size(); }

    std::string id_{"compiled-practice-board"};
    std::string stage_{"prelim"};
    std::vector<std::string> terrain_;
    std::array<Point, 2> calib_{};
    std::vector<BoostZone> zones_;
    std::vector<int> speeds_;
};

struct Beam {
    int seat{};
    int x{};
    int y{};
    char dir{'U'};
    bool alive{};
    int speed{1};
    int restart_in{};
};

struct InitState {
    int seat{};
    int max_turns{};
    GameMap map;
};

struct TurnState {
    int turn{};
    std::vector<std::string> owner;
    std::vector<std::string> contour;
    std::array<Beam, 2> beams{};
    std::array<int, 2> score{};
    std::array<int, 2> lead_turns{};
    std::array<int, 2> time_us{};
};

}  // namespace bot_sdk

#endif
