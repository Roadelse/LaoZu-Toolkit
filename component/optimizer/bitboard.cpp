/**
 * @file 位板启发式构造和分支定界，处理固定格形与锁格。
 * < Last Update @ 2026-12-02 13:16:00 >
 * @par implement
 * 2026-12-06  快速装入按红、橙、紫、蓝的保留件数优先比较。
 * 2026-12-03  支持先比已占格数再比共鸣的分支定界。
 * 2026-12-02  快速和分支定界均按实际占用的锁格扣减扩格预算。
 * 2026-11-30  快速填格与最优搜索共享原生求解，按秒报告可行布局。
 * 2026-11-29  用可行热启动、相同装备消重和容量上界搜索四种单值目标。
 */

#include <algorithm>
#include <array>
#include <bit>
#include <chrono>
#include <cstdint>
#include <functional>
#include <iostream>
#include <numeric>
#include <random>
#include <ranges>
#include <sstream>
#include <string>
#include <tuple>
#include <unordered_set>
#include <utility>
#include <vector>

using Mask = std::uint64_t;
using Value = std::int64_t;
using Clock = std::chrono::steady_clock;
using GradeCounts = std::array<int, 4>;
constexpr int packing_mode = 4;
constexpr int highest_grade = 5;

struct Score {
    Value points = 0;
    int area = 0;
    GradeCounts grades{};

    bool operator==(const Score&) const = default;
};

struct Placement {
    Mask cells, neighbors;
};

struct Item {
    int area, group, shape_group, seed;
    int grade = 1;
    Value base;
    std::vector<Placement> placements;
};

void count_grade(GradeCounts& counts, const Item& item) {
    if (item.grade > 1) {
        ++counts[highest_grade - item.grade];
    }
}

struct Option {
    int index;
    Value gain;
};

struct AvailableItem {
    int id;
    int maximum_neighbors = 0;
    Mask covered = 0;
    Mask neighborhood = 0;
    Value best_gain = 0;
    Value upper_weight = 0;
    std::vector<Option> options;
};

struct Search {
    std::vector<Item> items;
    std::vector<std::vector<Value>> adjacent, bag;
    Mask available, expandable;
    int capacity, expansion_budget, milliseconds;
    int fill_target = 0;
    std::mt19937 rng;
    std::uint64_t nodes = 0, trials = 0;
    bool complete = true;
    bool area_first = false;
    bool preserve_grades = false;
    Value upper_score = 0;
    Score best_score{};
    std::vector<int> best, current, last_choice;
    std::vector<std::pair<int, Mask>> placed;
    Clock::time_point deadline, next_progress;

    void report_progress() {
        const auto now = Clock::now();
        if (now < next_progress) {
            return;
        }
        next_progress = now + std::chrono::seconds(1);
        std::cout << "progress " << nodes << ' ' << trials;
        for (int choice : best) {
            std::cout << ' ' << choice;
        }
        std::cout << std::endl;
    }

    Score score_layout(const std::vector<int>& choices) const {
        Score score{};
        for (int i = 0; i < static_cast<int>(items.size()); ++i) {
            if (choices[i] < 0) {
                continue;
            }
            const Item& item = items[i];
            const Placement position = item.placements[choices[i]];
            score.points += item.base;
            score.area += item.area;
            count_grade(score.grades, item);
            for (int j = 0; j < i; ++j) {
                if (choices[j] >= 0) {
                    score.points += bag[i][j];
                    if (position.neighbors & items[j].placements[choices[j]].cells) {
                        score.points += adjacent[i][j];
                    }
                }
            }
        }
        return score;
    }

    static bool better(Score candidate, Score current, bool fill_first) {
        if (candidate.grades != current.grades) {
            return candidate.grades > current.grades;
        }
        return fill_first ? std::pair(candidate.area, candidate.points) > std::pair(current.area, current.points)
                          : std::pair(candidate.points, candidate.area) > std::pair(current.points, current.area);
    }

    bool improve(const std::vector<int>& choices, Score score, bool fill_first) {
        if (!better(score, best_score, fill_first)) {
            return false;
        }
        best = choices;
        best_score = score;
        return true;
    }

    void fill_beam(int target, Clock::time_point stop) {
        using Picks = std::vector<std::pair<int, int>>;
        using Remaining = std::vector<std::uint16_t>;
        struct State {
            Mask free;
            Remaining counts;
            int area;
            int expanded;
            Picks picks;
        };
        using Key = std::tuple<Mask, Remaining, int>;
        struct KeyHash {
            std::size_t operator()(const Key& key) const {
                const auto& [free, counts, expanded] = key;
                std::size_t hash = std::hash<Mask>{}(free) ^ std::hash<int>{}(expanded);
                for (auto count : counts) {
                    hash ^= count + 0x9e3779b9U + (hash << 6) + (hash >> 2);
                }
                return hash;
            }
        };
        struct Candidate {
            int group, index;
            Mask mask;
        };
        struct Layer {
            std::vector<State> states;
            std::unordered_set<Key, KeyHash> seen;

            void add(State state) {
                if (seen.emplace(state.free, state.counts, state.expanded).second) {
                    states.push_back(std::move(state));
                }
            }
        };

        std::vector<std::vector<int>> groups(items.size());
        for (int i = 0; i < static_cast<int>(items.size()); ++i) {
            if (!items[i].placements.empty()) {
                groups[items[i].shape_group].push_back(i);
            }
        }
        std::erase_if(groups, [](const auto& group) { return group.empty(); });
        Remaining sizes;
        std::vector<int> areas;
        std::vector<std::vector<Candidate>> by_cell(64);
        for (int g = 0; g < static_cast<int>(groups.size()); ++g) {
            auto& members = groups[g];
            std::stable_sort(members.begin(), members.end(), [&](int i, int j) {
                return items[i].base > items[j].base;
            });
            sizes.push_back(static_cast<std::uint16_t>(members.size()));
            const Item& exemplar = items[members.front()];
            areas.push_back(exemplar.area);
            for (int k = 0; k < static_cast<int>(exemplar.placements.size()); ++k) {
                const Mask mask = exemplar.placements[k].cells;
                for (Mask bits = mask; bits; bits &= bits - 1) {
                    by_cell[std::countr_zero(bits)].push_back({g, k, mask});
                }
            }
        }

        const Mask pool = available | expandable;
        const int pool_size = std::popcount(pool);
        for (bool reverse : {false, true}) {
            std::vector<Layer> frontier(pool_size + 1);
            frontier.front().add({pool, sizes, 0, 0, {}});
            for (int examined = 0; examined <= pool_size; ++examined) {
                auto& states = frontier[examined].states;
                std::stable_sort(states.begin(), states.end(), [](const State& a, const State& b) {
                    return a.area > b.area;
                });
                for (const auto& state : states | std::views::take(64)) {
                    report_progress();
                    if (Clock::now() >= stop) {
                        return;
                    }
                    if (state.area > best_score.area) {
                        std::vector<int> choices(items.size(), -1);
                        Remaining used(groups.size());
                        for (const auto& [group, k] : state.picks) {
                            choices[groups[group][used[group]++]] = k;
                        }
                        improve(choices, score_layout(choices), true);
                        if (best_score.area == target) {
                            return;
                        }
                    }
                    const int free_count = std::popcount(state.free & available) +
                                           std::min(expansion_budget - state.expanded,
                                                    std::popcount(state.free & expandable));
                    if (!state.free || state.area + free_count <= best_score.area) {
                        continue;
                    }
                    const int cell = reverse ? 63 - std::countl_zero(state.free) : std::countr_zero(state.free);
                    for (const auto& [group, k, mask] : by_cell[cell]) {
                        const int expanded = state.expanded + std::popcount(mask & expandable);
                        if (state.counts[group] && (mask & state.free) == mask && expanded <= expansion_budget) {
                            State next{state.free ^ mask, state.counts, state.area + areas[group], expanded, state.picks};
                            --next.counts[group];
                            next.picks.emplace_back(group, k);
                            frontier[examined + areas[group]].add(std::move(next));
                        }
                    }
                    frontier[examined + 1].add({state.free ^ (Mask(1) << cell), state.counts,
                                               state.area, state.expanded, state.picks});
                }
                frontier[examined] = {};
            }
        }
    }

    void quick(bool fill_first, Clock::time_point stop) {
        std::vector<int> order(items.size());
        std::iota(order.begin(), order.end(), 0);
        auto geometry_order = order;
        std::stable_sort(geometry_order.begin(), geometry_order.end(), [&](int i, int j) {
            return std::tuple(items[i].placements.size(), -items[i].area, -items[i].base) <
                   std::tuple(items[j].placements.size(), -items[j].area, -items[j].base);
        });
        auto score_order = geometry_order;
        std::stable_sort(score_order.begin(), score_order.end(), [&](int i, int j) {
            if (items[i].grade != items[j].grade) {
                return items[i].grade > items[j].grade;
            }
            return items[i].base * items[j].area > items[j].base * items[i].area;
        });
        const int target = std::min(capacity, std::accumulate(items.begin(), items.end(), 0, [](int sum, const Item& item) {
            return sum + (item.placements.empty() ? 0 : item.area);
        }));
        const auto started = Clock::now();
        std::uint64_t last_improvement = trials;
        for (int turn = 0; turn == 0 || Clock::now() < stop; ++turn) {
            if (trials - last_improvement >= (best_score.area == target ? 1024U : 4096U)) {
                break;
            }
            if (fill_first && !preserve_grades && turn == 16 && best_score.area < target) {
                const Score before = best_score;
                fill_beam(target, std::min(stop, Clock::now() + (stop - started) / 5));
                if (best_score.area < target && Clock::now() < stop) {
                    const auto original_deadline = deadline;
                    deadline = std::min(stop, Clock::now() + (stop - started) / 2);
                    fill_target = target;
                    visit(geometry_order, 0, {});
                    fill_target = 0;
                    deadline = original_deadline;
                    complete = true;
                }
                if (best_score != before) {
                    last_improvement = trials;
                }
            }
            const int variant = turn % 9;
            auto choices = best;
            order = geometry_order;
            if (variant == 1 || variant == 2) {
                std::fill(choices.begin(), choices.end(), -1);
                if (variant == 1) {
                    order = score_order;
                } else {
                    std::shuffle(order.begin(), order.end(), rng);
                }
            } else if (variant) {
                std::vector<int> removable;
                for (int i : order) {
                    if (choices[i] >= 0) {
                        removable.push_back(i);
                    }
                }
                if (!removable.empty() && (variant == 3 || variant == 4)) {
                    const int focus = removable[rng() % removable.size()];
                    const Placement pos = items[focus].placements[choices[focus]];
                    choices[focus] = -1;
                    std::shuffle(removable.begin(), removable.end(), rng);
                    int removed = 0;
                    for (int i : removable) {
                        if (choices[i] >= 0 && (items[i].placements[choices[i]].cells & pos.neighbors)) {
                            choices[i] = -1;
                            if (++removed == 4) {
                                break;
                            }
                        }
                    }
                } else {
                    std::shuffle(removable.begin(), removable.end(), rng);
                    for (int i : removable | std::views::take(1 + rng() % 7)) {
                        choices[i] = -1;
                    }
                }
                if (variant >= 5) {
                    std::shuffle(order.begin(), order.end(), rng);
                }
            }
            Mask occupied = 0;
            std::vector<std::pair<int, Mask>> selected;
            for (int i : order) {
                if (choices[i] >= 0) {
                    const Mask mask = items[i].placements[choices[i]].cells;
                    occupied |= mask;
                    selected.emplace_back(i, mask);
                }
            }
            for (int i : order) {
                if (std::popcount(occupied) == capacity) {
                    break;
                }
                if (choices[i] >= 0) {
                    continue;
                }
                const auto& placements = items[i].placements;
                const bool explore = variant >= 3 && rng() % 100 < 15;
                int chosen = -1;
                std::tuple<Value, int, int, int> best_rank{};
                unsigned compatible = 0;
                const int remaining_expansion = expansion_budget - std::popcount(occupied & expandable);
                for (int k = 0; k < static_cast<int>(placements.size()); ++k) {
                    const Placement pos = placements[k];
                    const int expanded = std::popcount(pos.cells & expandable);
                    if ((pos.cells & occupied) || expanded > remaining_expansion) {
                        continue;
                    }
                    if (explore) {
                        if (rng() % ++compatible == 0) {
                            chosen = k;
                        }
                        continue;
                    }
                    Value gain = 0;
                    for (const auto& [j, mask] : selected) {
                        gain += bag[i][j];
                        if (pos.neighbors & mask) {
                            gain += adjacent[i][j];
                        }
                    }
                    const auto rank = std::tuple(gain, -expanded, std::popcount(pos.neighbors & occupied),
                                                 -std::popcount(pos.neighbors & ~occupied));
                    if (chosen < 0 || rank > best_rank) {
                        chosen = k;
                        best_rank = rank;
                    }
                }
                if (chosen >= 0) {
                    choices[i] = chosen;
                    const Mask mask = placements[chosen].cells;
                    selected.emplace_back(i, mask);
                    occupied |= mask;
                }
            }
            ++trials;
            if (improve(choices, score_layout(choices), fill_first)) {
                last_improvement = trials;
            }
            report_progress();
        }
    }

    /**
     * @brief 搜索一个部分摆放。剩余装备的容量上界允许分数背包和部分相邻同时达成。
     * @par implement
     * 2026-12-02  在剩余扩格预算内建立分支及容量上界。
     * 2026-11-29  取逐件最大增益及可接触上界，按空余格与增益上界剪枝。
     */
    void visit(const std::vector<int>& remaining, Mask occupied, Score score) {
        if (fill_target ? score.area > best_score.area : better(score, best_score, area_first)) {
            best_score = score;
            best = current;
        }
        ++nodes;
        report_progress();
        if (fill_target && best_score.area >= fill_target) {
            return;
        }
        if (nodes > 1 && Clock::now() >= deadline) {
            complete = false;
            return;
        }

        const int free_cells = capacity - score.area;
        const int remaining_expansion = expansion_budget - std::popcount(occupied & expandable);
        std::vector<AvailableItem> active;
        active.reserve(remaining.size());
        int area_sum = 0;
        Mask coverable = 0;
        GradeCounts grade_bound = score.grades;
        for (int i : remaining) {
            const Item& item = items[i];
            AvailableItem entry;
            entry.id = i;
            for (int k = last_choice[item.group] + 1; k < static_cast<int>(item.placements.size()); ++k) {
                const Placement pos = item.placements[k];
                if ((pos.cells & occupied) || std::popcount(pos.cells & expandable) > remaining_expansion) {
                    continue;
                }
                Value gain = item.base;
                for (const auto& [j, cells] : placed) {
                    gain += bag[i][j];
                    if (pos.neighbors & cells) {
                        gain += adjacent[i][j];
                    }
                }
                entry.options.push_back({k, gain});
                entry.best_gain = std::max(entry.best_gain, gain);
                entry.covered |= pos.cells;
                entry.neighborhood |= pos.neighbors & ~occupied;
                entry.maximum_neighbors = std::max(entry.maximum_neighbors,
                                                   std::popcount(pos.neighbors & ~occupied));
            }
            if (!entry.options.empty()) {
                area_sum += item.area;
                coverable |= entry.covered;
                count_grade(grade_bound, item);
                active.push_back(std::move(entry));
            }
        }
        if (active.empty()) {
            if (nodes == 1) {
                upper_score = best_score.points;
            }
            return;
        }
        for (std::size_t grade = 0; grade < grade_bound.size(); ++grade) {
            grade_bound[grade] = std::min(grade_bound[grade], score.grades[grade] + free_cells);
        }
        if (grade_bound < best_score.grades) {
            return;
        }

        Value bound = score.points;
        if (!fill_target) {
            // 将未来双件加成平分到两端。每件物品最多接触与其外沿空格数相同的其他件数。
            for (auto& entry : active) {
                const int i = entry.id;
                Value global = 0;
                std::vector<Value> contacts;
                for (const auto& other : active) {
                    const int j = other.id;
                    if (i == j || items[i].area + items[j].area > free_cells) {
                        continue;
                    }
                    global += (bag[i][j] + 1) / 2;
                    if (adjacent[i][j] > 0 && (entry.neighborhood & other.covered) &&
                        (other.neighborhood & entry.covered)) {
                        contacts.push_back((adjacent[i][j] + 1) / 2);
                    }
                }
                const int count = std::min(entry.maximum_neighbors, static_cast<int>(contacts.size()));
                if (count < static_cast<int>(contacts.size()) && count > 0) {
                    std::nth_element(contacts.begin(), contacts.begin() + count, contacts.end(), std::greater<Value>());
                }
                entry.upper_weight = entry.best_gain + global + std::accumulate(contacts.begin(), contacts.begin() + count, Value(0));
            }
            std::vector<int> order(active.size());
            std::iota(order.begin(), order.end(), 0);
            std::sort(order.begin(), order.end(), [&](int a, int b) {
                const auto& left = active[a];
                const auto& right = active[b];
                return left.upper_weight * items[right.id].area > right.upper_weight * items[left.id].area;
            });
            int space = free_cells;
            for (int index : order) {
                const auto& entry = active[index];
                const int area = items[entry.id].area;
                const int taken = std::min(area, space);
                bound += (entry.upper_weight * taken + area - 1) / area;
                space -= taken;
                if (!space) {
                    break;
                }
            }
        }
        const int area_bound = score.area + std::min({free_cells, std::popcount(coverable), area_sum});
        const auto can_improve = [&]() {
            if (fill_target) {
                return best_score.area < fill_target && area_bound > best_score.area;
            }
            return better(Score{bound, area_bound, grade_bound}, best_score, area_first);
        };
        if (nodes == 1) {
            upper_score = bound;
        }
        if (!can_improve()) {
            return;
        }

        // 同一配置和觉醒等级的实例交换位置不影响目标，按实例顺序分配递增的平移索引。
        auto chosen = active.begin();
        std::vector<bool> seen(items.size(), false);
        for (auto entry = active.begin(); entry != active.end(); ++entry) {
            const Item& item = items[entry->id];
            if (seen[item.group]) {
                continue;
            }
            seen[item.group] = true;
            if (entry->options.size() < chosen->options.size() ||
                (entry->options.size() == chosen->options.size() && entry->upper_weight > chosen->upper_weight)) {
                chosen = entry;
            }
        }
        const int i = chosen->id;
        const Item& item = items[i];
        std::vector<int> next;
        next.reserve(active.size() - 1);
        for (const auto& entry : active) {
            if (entry.id != i) {
                next.push_back(entry.id);
            }
        }
        std::sort(chosen->options.begin(), chosen->options.end(), [](const Option& a, const Option& b) {
            return a.gain != b.gain ? a.gain > b.gain : a.index < b.index;
        });

        const int previous = last_choice[item.group];
        Score next_score = score;
        next_score.area += item.area;
        count_grade(next_score.grades, item);
        for (const Option option : chosen->options) {
            const Mask mask = item.placements[option.index].cells;
            current[i] = last_choice[item.group] = option.index;
            placed.emplace_back(i, mask);
            next_score.points = score.points + option.gain;
            visit(next, occupied | mask, next_score);
            placed.pop_back();
            current[i] = -1;
            last_choice[item.group] = previous;
            if (!complete) {
                return;
            }
            if (!can_improve()) {
                return;
            }
        }
        std::erase_if(next, [&](int id) { return items[id].group == item.group; });
        visit(next, occupied, score);
    }
};

/**
 * @brief 从标准输入读入离散问题和热启动，输出证明状态、分数上界及各实例的平移索引。
 * @par implement
 * 2026-12-02  支持可选的扩格掩码和预算，同时兼容已运行服务的旧版输入。
 * 2026-11-29  兼容棋盘不可用格及可跳过的装备。
 */
int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    Search search;
    int size, mode;
    std::uint32_t seed;
    std::string line;
    if (!std::getline(std::cin, line)) {
        return 2;
    }
    std::istringstream header(line);
    if (!(header >> mode >> size >> search.available >> search.milliseconds >> seed)) {
        return 2;
    }
    search.expandable = 0;
    search.expansion_budget = 0;
    //> 已启动的服务可能仍使用仅含五项的旧版请求。
    if (!(header >> std::ws).eof() && !(header >> search.expandable >> search.expansion_budget)) {
        return 2;
    }
    if (mode < 0 || mode > packing_mode || size < 1 || search.milliseconds < 1 ||
        (search.available & search.expandable) || search.expansion_budget < 0 ||
        search.expansion_budget > std::popcount(search.expandable)) {
        return 2;
    }
    search.capacity = std::popcount(search.available) + search.expansion_budget;
    search.rng.seed(seed);
    search.items.resize(size);
    search.best.assign(size, -1);
    search.current = search.last_choice = search.best;
    for (auto& item : search.items) {
        int count;
        if (!(std::cin >> item.area >> item.base >> item.group >> item.shape_group >> item.seed >> count) ||
            item.area < 1 || item.area > 64 || item.base < 0 || item.group < 0 || item.group >= size ||
            item.shape_group < 0 || item.shape_group >= size || count < 0 || count > 64 || item.seed < -1 || item.seed >= count) {
            return 2;
        }
        if (mode == packing_mode && (!(std::cin >> item.grade) || item.grade < 1 || item.grade > highest_grade)) {
            return 2;
        }
        search.preserve_grades |= item.grade > 1;
        item.placements.resize(count);
        for (auto& placement : item.placements) {
            if (!(std::cin >> placement.cells >> placement.neighbors) || std::popcount(placement.cells) != item.area ||
                (placement.cells & ~(search.available | search.expandable))) {
                return 2;
            }
        }
    }
    for (auto* table : {&search.adjacent, &search.bag}) {
        table->assign(size, std::vector<Value>(size));
        for (auto& row : *table) {
            for (Value& entry : row) {
                if (!(std::cin >> entry) || entry < 0) {
                    return 2;
                }
            }
        }
    }

    Mask seeded = 0;
    for (int i = 0; i < size; ++i) {
        const Item& item = search.items[i];
        if (item.seed < 0) {
            continue;
        }
        const Placement position = item.placements[item.seed];
        if (position.cells & (seeded | ~search.available)) {
            return 2;
        }
        seeded |= position.cells;
        search.best[i] = item.seed;
    }
    search.best_score = search.score_layout(search.best);
    const auto start = Clock::now();
    search.deadline = start + std::chrono::milliseconds(search.milliseconds);
    search.next_progress = start + std::chrono::seconds(1);
    const auto warm_ms = std::min(200, search.milliseconds * 16 / 100);
    const auto warm_deadline = start + std::chrono::milliseconds(warm_ms);
    const bool exact = mode >= 2;
    search.area_first = mode == 0 || mode == 3 || mode == packing_mode;
    search.quick(search.area_first, exact ? warm_deadline : search.deadline);
    int status = 2;
    Value upper = -1;
    if (exact) {
        std::vector<int> remaining(size);
        std::iota(remaining.begin(), remaining.end(), 0);
        search.visit(remaining, 0, {});
        status = search.complete;
        upper = search.complete ? search.best_score.points : search.upper_score;
    }
    std::cout << "result " << status << ' ' << search.nodes << ' ' << search.trials << ' ' << upper;
    for (int choice : search.best) {
        std::cout << ' ' << choice;
    }
    std::cout << '\n';
}
