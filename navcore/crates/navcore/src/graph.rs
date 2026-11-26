//! Построение графа из скачанных структур (перенос `routing.build_graph` и слияния экспортов из `golden_support.build`).
//!
//! Детерминизм входит в спецификацию: узлы обходятся по возрастанию id, группы по возрастанию ключа, поэтому
//! порядок виртуальных рёбер не зависит от порядка входных данных.

use std::collections::{BTreeMap, HashMap, HashSet};

use crate::model::{Export, GeoPoint, OutdoorLink, Point};
use crate::util::{floor_number, haversine_m};

/// Стоимость перехода по лестнице/лифту за один этаж (метры-эквивалент).
pub const INTER_FLOOR_COST: f64 = 15.0;
/// Стоимость горизонтального перехода между строениями.
pub const PASSAGE_COST: f64 = 5.0;
/// Надбавка к уличному ребру между выходами ОДНОГО здания: лучше пройти внутри.
pub const SAME_BUILDING_OUTDOOR_PENALTY: f64 = 80.0;
/// Надбавка за ребро через лестницу при «без лестниц» (практически запрет, если есть обход).
pub const STAIRS_AVOID_PENALTY: f64 = 100_000.0;

pub(crate) fn is_inter_floor(node_type: &str) -> bool {
    node_type == "stairs" || node_type == "elevator"
}

#[derive(Debug, Clone)]
pub(crate) struct Node {
    pub id: i64,
    pub plan_id: i64,
    pub floor_id: i64,
    pub x: f64,
    pub y: f64,
    pub name: Option<String>,
    pub node_type: String,
    pub floor_name: String,
    pub structure_name: String,
    pub building_name: String,
    pub lat: Option<f64>,
    pub lon: Option<f64>,
    pub shaft_id: Option<i64>,
    pub floor_level: Option<f64>,
    pub exit_zone: String,
}

impl Node {
    pub fn has_name(&self) -> bool {
        self.name.as_deref().is_some_and(|n| !n.is_empty())
    }
}

#[derive(Debug, Clone)]
pub(crate) struct PlanMeta {
    pub photo_url: Option<String>,
    pub image_pixel_width: Option<f64>,
    pub image_pixel_height: Option<f64>,
    pub real_width: Option<f64>,
}

pub(crate) type Pair = (i64, i64);

#[derive(Debug, Default)]
pub(crate) struct Graph {
    pub nodes: HashMap<i64, Node>,
    pub adjacency: HashMap<i64, Vec<(i64, f64)>>,
    /// (min_id, max_id) → стоимость (при параллельных рёбрах наименьшая — то, что видит Дейкстра).
    pub edge_costs: HashMap<Pair, f64>,
    /// (from, to) как сохранено → путевые точки; при обратном проходе разворачиваются.
    pub edge_waypoints: HashMap<Pair, Vec<Point>>,
    pub plans: HashMap<i64, PlanMeta>,
    /// объект → узлы-входы (при повторе id побеждает последний экспорт).
    pub objects: HashMap<i64, Vec<i64>>,
    /// (from, to) в обе стороны → (длина, путь); только не закрытые уличные ссылки.
    pub outdoor_paths: HashMap<Pair, (f64, Vec<GeoPoint>)>,
    pub stairs_ids: HashSet<i64>,
}

fn pair(a: i64, b: i64) -> Pair {
    (a.min(b), a.max(b))
}

impl Graph {
    pub fn build(exports: &[Export]) -> Graph {
        let mut g = Graph::default();
        g.add_nodes_plans_objects(exports);
        g.add_real_edges(exports);
        let links = collect_outdoor_links(exports);
        g.add_inter_floor_edges();
        g.add_passage_edges();
        g.add_outdoor_exit_edges(&links);
        g.outdoor_paths = outdoor_path_map(&links);
        g.stairs_ids = g.nodes.values().filter(|n| n.node_type == "stairs").map(|n| n.id).collect();
        g
    }

    fn add_nodes_plans_objects(&mut self, exports: &[Export]) {
        for ex in exports {
            let floor_by_plan: HashMap<i64, &crate::model::Floor> =
                ex.floors.iter().filter_map(|f| f.plan.as_ref().map(|p| (p.id, f))).collect();
            for n in &ex.nav_nodes {
                // при повторе id побеждает первый экспорт; узел без этажа с таким планом пропускается
                if self.nodes.contains_key(&n.id) {
                    continue;
                }
                let Some(fl) = floor_by_plan.get(&n.plan_id) else { continue };
                self.nodes.insert(
                    n.id,
                    Node {
                        id: n.id,
                        plan_id: n.plan_id,
                        floor_id: fl.id,
                        x: n.x,
                        y: n.y,
                        name: n.name.clone(),
                        node_type: n.node_type.clone(),
                        floor_name: fl.name.clone(),
                        structure_name: ex.structure_name.clone(),
                        building_name: ex.building_name.clone(),
                        lat: n.lat,
                        lon: n.lon,
                        shaft_id: n.shaft_id,
                        floor_level: fl.level,
                        exit_zone: n.exit_zone.clone().filter(|z| !z.is_empty()).unwrap_or_else(|| "outside".into()),
                    },
                );
                self.adjacency.entry(n.id).or_default();
            }
            for o in &ex.objects {
                self.objects.insert(o.id, o.entry_node_ids.clone());
            }
            for fl in &ex.floors {
                if let Some(p) = &fl.plan {
                    self.plans.insert(
                        p.id,
                        PlanMeta {
                            photo_url: p.photo_url.clone(),
                            image_pixel_width: p.image_pixel_width,
                            image_pixel_height: p.image_pixel_height,
                            real_width: p.real_width,
                        },
                    );
                }
            }
        }
    }

    /// nav_edges и cross_structure_edges всех экспортов; id повторно не берётся; ребро с неизвестным концом пропускается
    /// (рёбра берутся ПОСЛЕ всех узлов: ребро одной структуры может кончаться в другой).
    fn add_real_edges(&mut self, exports: &[Export]) {
        let mut seen: HashSet<i64> = HashSet::new();
        for ex in exports {
            for e in ex.nav_edges.iter().chain(ex.cross_structure_edges.iter()) {
                if !seen.insert(e.id) {
                    continue;
                }
                if !(self.nodes.contains_key(&e.from_node_id) && self.nodes.contains_key(&e.to_node_id)) {
                    continue;
                }
                let cost = e.distance * e.weight;
                self.add_undirected(e.from_node_id, e.to_node_id, cost);
                if let Some(wps) = e.waypoints.as_ref().filter(|w| !w.is_empty()) {
                    self.edge_waypoints.insert((e.from_node_id, e.to_node_id), wps.clone());
                }
            }
        }
    }

    fn add_undirected(&mut self, a: i64, b: i64, cost: f64) {
        self.adjacency.entry(a).or_default().push((b, cost));
        self.adjacency.entry(b).or_default().push((a, cost));
        let key = pair(a, b);
        let best = self.edge_costs.get(&key).map_or(cost, |&old| cost.min(old));
        self.edge_costs.insert(key, best);
    }

    /// Лестницы и лифты: узлы одной шахты связаны попарно (не цепочкой: поездка 1→9 остаётся одним шагом);
    /// узлы без шахты — по старому правилу (название, тип, структура).
    fn add_inter_floor_edges(&mut self) {
        for group in self.vertical_groups() {
            for i in 0..group.len() {
                for j in (i + 1)..group.len() {
                    let (a, b) = (group[i], group[j]);
                    if self.nodes[&a].plan_id != self.nodes[&b].plan_id {
                        let cost = inter_floor_cost(&self.nodes[&a], &self.nodes[&b]);
                        self.add_undirected(a, b, cost);
                    }
                }
            }
        }
    }

    pub fn vertical_groups(&self) -> Vec<Vec<i64>> {
        let mut by_shaft: BTreeMap<i64, Vec<i64>> = BTreeMap::new();
        let mut by_name: BTreeMap<(String, String, String), Vec<i64>> = BTreeMap::new();
        for nid in self.sorted_ids() {
            let node = &self.nodes[&nid];
            if !is_inter_floor(&node.node_type) {
                continue;
            }
            if let Some(shaft) = node.shaft_id {
                by_shaft.entry(shaft).or_default().push(nid);
            } else if node.has_name() {
                by_name
                    .entry((node.name.clone().unwrap_or_default(), node.node_type.clone(), node.structure_name.clone()))
                    .or_default()
                    .push(nid);
            }
        }
        by_shaft.into_values().chain(by_name.into_values()).collect()
    }

    /// Переходы между строениями: точное совпадение названия в пределах здания, узлы на разных планах.
    fn add_passage_edges(&mut self) {
        let mut passages: BTreeMap<(String, String), Vec<i64>> = BTreeMap::new();
        for nid in self.sorted_ids() {
            let node = &self.nodes[&nid];
            if node.node_type == "passage" && node.has_name() {
                passages
                    .entry((node.name.clone().unwrap_or_default(), node.building_name.clone()))
                    .or_default()
                    .push(nid);
            }
        }
        for group in passages.into_values() {
            for i in 0..group.len() {
                for j in (i + 1)..group.len() {
                    let (a, b) = (group[i], group[j]);
                    if self.nodes[&a].plan_id != self.nodes[&b].plan_id {
                        self.add_undirected(a, b, PASSAGE_COST);
                    }
                }
            }
        }
    }

    /// Уличные рёбра между выходами одного класса (exit_zone) на разных планах. Пара со ссылкой берёт её длину
    /// (blocked — ребра нет); без ссылки — прямая по GPS, если координаты есть у обоих.
    fn add_outdoor_exit_edges(&mut self, links: &BTreeMap<Pair, OutdoorLink>) {
        let exits: Vec<Node> =
            self.sorted_ids().into_iter().map(|id| self.nodes[&id].clone()).filter(|n| n.node_type == "exit").collect();
        for i in 0..exits.len() {
            for j in (i + 1)..exits.len() {
                let (a, b) = (&exits[i], &exits[j]);
                if a.plan_id == b.plan_id || a.exit_zone != b.exit_zone {
                    continue;
                }
                let link = links.get(&pair(a.id, b.id));
                if link.is_some_and(|l| l.blocked) {
                    continue;
                }
                let mut cost = if let Some(l) = link {
                    l.distance_m
                } else if let (Some(la), Some(oa), Some(lb), Some(ob)) = (a.lat, a.lon, b.lat, b.lon) {
                    haversine_m(la, oa, lb, ob)
                } else {
                    continue;
                };
                if a.building_name == b.building_name {
                    cost += SAME_BUILDING_OUTDOOR_PENALTY;
                }
                self.add_undirected(a.id, b.id, cost);
            }
        }
    }

    pub fn sorted_ids(&self) -> Vec<i64> {
        let mut ids: Vec<i64> = self.nodes.keys().copied().collect();
        ids.sort_unstable();
        ids
    }

    pub fn edge_cost(&self, a: i64, b: i64) -> f64 {
        self.edge_costs.get(&pair(a, b)).copied().unwrap_or(0.0)
    }
}

/// Ссылки всех экспортов; пара указана в обеих структурах — берётся первая (ключ — неупорядоченная пара).
fn collect_outdoor_links(exports: &[Export]) -> BTreeMap<Pair, OutdoorLink> {
    let mut links = BTreeMap::new();
    for l in exports.iter().flat_map(|e| e.outdoor_links.iter()) {
        links.entry(pair(l.from_node_id, l.to_node_id)).or_insert_with(|| l.clone());
    }
    links
}

fn outdoor_path_map(links: &BTreeMap<Pair, OutdoorLink>) -> HashMap<Pair, (f64, Vec<GeoPoint>)> {
    let mut out = HashMap::new();
    for l in links.values().filter(|l| !l.blocked) {
        let fwd: Vec<GeoPoint> = l.path.clone().unwrap_or_default();
        let mut rev = fwd.clone();
        rev.reverse();
        out.insert((l.from_node_id, l.to_node_id), (l.distance_m, fwd));
        out.insert((l.to_node_id, l.from_node_id), (l.distance_m, rev));
    }
    out
}

/// Уровни двух этажей: `Floor.level` берётся только если он есть у ОБОИХ, иначе оба — число из названия этажа.
pub(crate) fn levels(a: &Node, b: &Node) -> (f64, f64) {
    match (a.floor_level, b.floor_level) {
        (Some(la), Some(lb)) => (la, lb),
        _ => (floor_number(&a.floor_name) as f64, floor_number(&b.floor_name) as f64),
    }
}

/// Стоимость хода по лестнице/лифту растёт с числом пересечённых этажей (1→9 = 8×).
pub(crate) fn inter_floor_cost(a: &Node, b: &Node) -> f64 {
    let (la, lb) = levels(a, b);
    INTER_FLOOR_COST * (la - lb).abs().max(1.0)
}
