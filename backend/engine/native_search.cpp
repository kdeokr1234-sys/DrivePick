// Derived from drivepick-fast-v2.OdqRmv/drivepick_search.cpp's two-frontier CSR search.
// Reusable search storage, correct min-frontier stopping, and per-query edge costs.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <queue>
#include <vector>

namespace {
using I = std::int32_t;
constexpr double inf = std::numeric_limits<double>::infinity();
struct Entry { double cost; I node; };
struct Later {
    bool operator()(const Entry& a, const Entry& b) const {
        return a.cost == b.cost ? a.node > b.node : a.cost > b.cost;
    }
};
struct Frontier {
    std::vector<double> distance;
    std::vector<I> parent, edge;
    std::vector<std::uint32_t> seen;
    std::priority_queue<Entry, std::vector<Entry>, Later> queue;
    explicit Frontier(I n) : distance(n), parent(n), edge(n), seen(n, 0) {}
};
struct Router {
    I n, m, feature_count;
    const I *offset, *neighbor, *edge_id;
    const double *length, *seconds, *preferences;
    std::array<Frontier, 2> fronts;
    std::uint32_t epoch = 0;
    Router(I n_, I m_, I f_, const I* o, const I* v, const I* e,
           const double* l, const double* s, const double* p)
        : n(n_), m(m_), feature_count(f_), offset(o), neighbor(v), edge_id(e), length(l), seconds(s),
          preferences(p), fronts{Frontier(n_), Frontier(n_)} {}

    I path(I source, I target, I feature, double strength, double time_strength,
           const double* narrow, const double* relative, const double* potential,
           double potential_scale, I* output, std::int64_t* visits) {
        if (source < 0 || target < 0 || source >= n || target >= n || feature < -1 || feature >= feature_count
                || strength < 0 || time_strength < 0) return -2;
        *visits = 0;
        if (source == target) return 0;
        if (++epoch == 0) {
            for (auto& f : fronts) std::fill(f.seen.begin(), f.seen.end(), 0);
            epoch = 1;
        }
        for (auto& f : fronts) f.queue = {};
        auto get = [&](I side, I node) {
            return fronts[side].seen[node] == epoch ? fronts[side].distance[node] : inf;
        };
        auto set = [&](I side, I node, double cost, I parent, I edge) {
            auto& f = fronts[side];
            f.seen[node] = epoch; f.distance[node] = cost;
            f.parent[node] = parent; f.edge[node] = edge;
            f.queue.push({cost, node});
        };
        auto trim = [&](I side) {
            auto& f = fronts[side];
            while (!f.queue.empty() && f.queue.top().cost != get(side, f.queue.top().node)) f.queue.pop();
        };
        set(0, source, 0, -1, -1); set(1, target, 0, -1, -1);
        double best = inf;
        I meeting = -1;
        while (true) {
            trim(0); trim(1);
            if (fronts[0].queue.empty() || fronts[1].queue.empty()) break;
            if (fronts[0].queue.top().cost + fronts[1].queue.top().cost >= best) break;
            I side = fronts[0].queue.top().cost <= fronts[1].queue.top().cost ? 0 : 1;
            auto& f = fronts[side];
            Entry entry = f.queue.top(); f.queue.pop(); ++*visits;
            I row = side * (n + 1) + entry.node;
            for (I a = offset[row]; a < offset[row + 1]; ++a) {
                I v = neighbor[a], e = edge_id[a];
                double cost = length[e];
                if (feature >= 0) {
                    double score = preferences[feature * std::int64_t(m) + e];
                    if (feature == 6) {
                        // Culture has partial coverage: unknown edges keep their base cost.
                        // Reward only observed culture; do not impute a score for unknown edges.
                        cost *= 1 + narrow[e] + strength * relative[e];
                        if (std::isfinite(score)) cost /= 1 + strength * score;
                    } else {
                        cost *= 1 + narrow[e] + strength * (1 - score + relative[e]);
                    }
                    cost += time_strength * seconds[e];
                }
                // Balanced feasible potential: a nonnegative reweighting of exactly
                // the same graph. Forward and reverse searches use the same arc cost.
                double delta = potential_scale * (potential[v] - potential[entry.node]);
                cost += side == 0 ? delta : -delta;
                if (cost < -1e-6) return -2;
                cost = std::max(0., cost);
                double candidate = entry.cost + cost;
                if (candidate >= get(side, v)) continue;
                set(side, v, candidate, entry.node, e);
                double total = candidate + get(1 - side, v);
                if (total < best) { best = total; meeting = v; }
            }
        }
        if (meeting < 0) return -1;
        I count = 0;
        for (I v = meeting; v != source; v = fronts[0].parent[v]) {
            if (count >= n || fronts[0].parent[v] < 0) return -2;
            output[count++] = fronts[0].edge[v];
        }
        std::reverse(output, output + count);
        for (I v = meeting; v != target; v = fronts[1].parent[v]) {
            if (count >= n || fronts[1].parent[v] < 0) return -2;
            output[count++] = fronts[1].edge[v];
        }
        return count;
    }
};
}

extern "C" void* drivepick_create(I n, I m, I features, const I* o, const I* v, const I* e,
                                  const double* l, const double* s, const double* p) noexcept {
    try { return new Router(n, m, features, o, v, e, l, s, p); } catch (...) { return nullptr; }
}
extern "C" void drivepick_destroy(void* context) noexcept { delete static_cast<Router*>(context); }
extern "C" I drivepick_query(void* context, I source, I target, I feature, double strength,
                             double time_strength, const double* narrow, const double* relative,
                             const double* potential, double potential_scale,
                             I* output, std::int64_t* visits) noexcept {
    try { return static_cast<Router*>(context)->path(source, target, feature, strength, time_strength,
                                                    narrow, relative, potential, potential_scale, output, visits); }
    catch (...) { return -2; }
}
