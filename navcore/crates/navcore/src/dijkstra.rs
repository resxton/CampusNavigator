//! Кратчайший путь: Дейкстра с несколькими стартами и несколькими финишами (как в Python-эталоне).
//!
//! Детерминизм: в куче лежат (стоимость, id), поэтому равные по стоимости узлы выходят по возрастанию id;
//! лучший финиш выбирается по (стоимость, id).

use std::cmp::Ordering;
use std::collections::{BinaryHeap, HashMap, HashSet};

#[derive(Clone, Copy, PartialEq)]
struct Entry(f64, i64);

impl Eq for Entry {}

impl Ord for Entry {
    // BinaryHeap — максимум-куча, нужен минимум: сравнение развёрнуто
    fn cmp(&self, other: &Self) -> Ordering {
        other.0.total_cmp(&self.0).then(other.1.cmp(&self.1))
    }
}

impl PartialOrd for Entry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// Штраф «без лестниц»: к стоимости любого ребра, у которого хотя бы один конец в `ids`, добавляется `penalty`.
/// Сам граф не меняется (он общий и кешируется), штраф применяется при просмотре рёбер.
pub(crate) struct Penalty<'a> {
    pub ids: &'a HashSet<i64>,
    pub amount: f64,
}

/// Возвращает (стоимость, путь) или None, если пути нет. Стоимость включает штраф, если он задан.
pub(crate) fn dijkstra(
    adjacency: &HashMap<i64, Vec<(i64, f64)>>,
    starts: &[i64],
    ends: &[i64],
    penalty: Option<&Penalty>,
) -> Option<(f64, Vec<i64>)> {
    let mut dist: HashMap<i64, f64> = HashMap::new();
    let mut prev: HashMap<i64, Option<i64>> = HashMap::new();
    let mut heap = BinaryHeap::new();

    for &s in starts {
        dist.insert(s, 0.0);
        prev.insert(s, None);
        heap.push(Entry(0.0, s));
    }
    let end_set: HashSet<i64> = ends.iter().copied().collect();

    while let Some(Entry(cost, u)) = heap.pop() {
        if cost > dist.get(&u).copied().unwrap_or(f64::INFINITY) {
            continue;
        }
        if end_set.contains(&u) {
            break;
        }
        if let Some(neighbors) = adjacency.get(&u) {
            for &(v, w) in neighbors {
                let w = match penalty {
                    Some(p) if p.ids.contains(&u) || p.ids.contains(&v) => w + p.amount,
                    _ => w,
                };
                let new_cost = cost + w;
                if new_cost < dist.get(&v).copied().unwrap_or(f64::INFINITY) {
                    dist.insert(v, new_cost);
                    prev.insert(v, Some(u));
                    heap.push(Entry(new_cost, v));
                }
            }
        }
    }

    let (best_cost, best_end) = ends
        .iter()
        .filter_map(|e| dist.get(e).map(|&d| (d, *e)))
        .min_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)))?;

    let mut path = vec![best_end];
    let mut cur = best_end;
    while let Some(Some(p)) = prev.get(&cur) {
        path.push(*p);
        cur = *p;
    }
    path.reverse();
    Some((best_cost, path))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Простой независимый эталон: Беллман–Форд по ребрам (стоимость до ближайшего финиша).
    fn oracle(adjacency: &HashMap<i64, Vec<(i64, f64)>>, starts: &[i64], ends: &[i64]) -> f64 {
        let mut dist: HashMap<i64, f64> = starts.iter().map(|&s| (s, 0.0)).collect();
        for _ in 0..adjacency.len() + 1 {
            let mut changed = false;
            for (&u, ns) in adjacency {
                let Some(&du) = dist.get(&u) else { continue };
                for &(v, w) in ns {
                    if du + w < dist.get(&v).copied().unwrap_or(f64::INFINITY) {
                        dist.insert(v, du + w);
                        changed = true;
                    }
                }
            }
            if !changed {
                break;
            }
        }
        ends.iter().filter_map(|e| dist.get(e)).copied().fold(f64::INFINITY, f64::min)
    }

    struct Rng(u64);
    impl Rng {
        fn next(&mut self) -> u64 {
            self.0 ^= self.0 << 13;
            self.0 ^= self.0 >> 7;
            self.0 ^= self.0 << 17;
            self.0
        }
        fn below(&mut self, n: u64) -> u64 {
            self.next() % n
        }
    }

    fn random_graph(seed: u64) -> (HashMap<i64, Vec<(i64, f64)>>, Vec<i64>, Vec<i64>) {
        let mut rng = Rng(seed.wrapping_mul(0x9E37_79B9_7F4A_7C15) | 1);
        let n = 8 + rng.below(40) as i64;
        let mut adj: HashMap<i64, Vec<(i64, f64)>> = (1..=n).map(|i| (i, vec![])).collect();
        for _ in 0..(n * 2) {
            let (a, b) = (1 + rng.below(n as u64) as i64, 1 + rng.below(n as u64) as i64);
            if a == b {
                continue;
            }
            let w = (1 + rng.below(40)) as f64 * 0.5; // много равных стоимостей: проверяем и ничьи
            adj.get_mut(&a).unwrap().push((b, w));
            adj.get_mut(&b).unwrap().push((a, w));
        }
        let pick = |rng: &mut Rng| (0..1 + rng.below(3)).map(|_| 1 + rng.below(n as u64) as i64).collect::<Vec<_>>();
        let starts = pick(&mut rng);
        let ends = pick(&mut rng);
        (adj, starts, ends)
    }

    #[test]
    fn cost_matches_the_oracle_on_random_graphs() {
        for seed in 0..300 {
            let (adj, starts, ends) = random_graph(seed);
            let got = dijkstra(&adj, &starts, &ends, None);
            let want = oracle(&adj, &starts, &ends);
            match got {
                Some((cost, path)) => {
                    assert!((cost - want).abs() < 1e-9, "seed {seed}: {cost} != {want}");
                    assert!(starts.contains(&path[0]) && ends.contains(path.last().unwrap()), "seed {seed}");
                    let walked: f64 = path.windows(2).map(|w| adj[&w[0]].iter().filter(|e| e.0 == w[1]).map(|e| e.1).fold(f64::INFINITY, f64::min)).sum();
                    assert!((walked - cost).abs() < 1e-9, "seed {seed}: путь не соответствует стоимости");
                }
                None => assert!(want.is_infinite(), "seed {seed}: путь есть, а Дейкстра не нашла"),
            }
        }
    }

    #[test]
    fn result_does_not_depend_on_adjacency_order() {
        for seed in 0..200 {
            let (adj, starts, ends) = random_graph(seed);
            let base = dijkstra(&adj, &starts, &ends, None);
            let mut reversed = adj.clone();
            for ns in reversed.values_mut() {
                ns.reverse();
            }
            assert_eq!(base, dijkstra(&reversed, &starts, &ends, None), "seed {seed}");
        }
    }

    #[test]
    fn penalty_steers_the_path_but_the_graph_stays_untouched() {
        // 1 —(1)— 2 —(1)— 4 ; 1 —(5)— 3 —(5)— 4: через узел 2 (лестница) дёшево, но со штрафом путь идёт через 3
        let mut adj: HashMap<i64, Vec<(i64, f64)>> = HashMap::new();
        for (a, b, w) in [(1, 2, 1.0), (2, 4, 1.0), (1, 3, 5.0), (3, 4, 5.0)] {
            adj.entry(a).or_default().push((b, w));
            adj.entry(b).or_default().push((a, w));
        }
        let stairs: HashSet<i64> = [2].into_iter().collect();
        let pen = Penalty { ids: &stairs, amount: 100_000.0 };
        assert_eq!(dijkstra(&adj, &[1], &[4], None).unwrap().1, vec![1, 2, 4]);
        assert_eq!(dijkstra(&adj, &[1], &[4], Some(&pen)).unwrap().1, vec![1, 3, 4]);
        assert_eq!(dijkstra(&adj, &[1], &[4], None).unwrap().1, vec![1, 2, 4], "граф не должен меняться");
    }

    #[test]
    fn unreachable_is_none() {
        let adj: HashMap<i64, Vec<(i64, f64)>> = [(1, vec![]), (2, vec![])].into_iter().collect();
        assert!(dijkstra(&adj, &[1], &[2], None).is_none());
    }
}
