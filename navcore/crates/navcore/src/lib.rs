//! navcore – ядро маршрутизации навигатора МГТУ.
//!
//! Один граф и один алгоритм для всех платформ (сервер, iOS, Android, веб). Граница ядра – данные:
//! на входе скачанные структуры (`Export`, тот же формат, что у `/mobile/offline/export`) и запрос (`Query`),
//! на выходе `Route` (шаги, сегменты по планам, суммарная длина).
//!
//! ```
//! # use navcore::{Engine, Query};
//! let engine = Engine::from_json(r#"[]"#).unwrap();
//! let query: Query = serde_json::from_str(r#"{"from":{"kind":"node","id":1},"to":{"kind":"node","id":2}}"#).unwrap();
//! assert!(engine.route(&query).is_err()); // в пустом графе таких узлов нет
//! ```

mod dijkstra;
mod graph;
pub mod model;
mod steps;
pub mod util;

use std::fmt;

use dijkstra::{dijkstra, Penalty};
use graph::{Graph, PlanMeta, STAIRS_AVOID_PENALTY};
pub use model::{Endpoint, Export, GeoPoint, Point, Query, Route, Segment, Step};

/// Версия движка. Меняется при изменении результата маршрута; клиенты могут сверять её с версией данных.
pub const ENGINE_VERSION: u32 = 2;

#[derive(Debug, Clone, PartialEq)]
pub enum RouteError {
    /// Конец маршрута не найден в графе (`"from"` или `"to"`): нет такого помещения/узла или у помещения нет входов.
    EndpointNotFound(&'static str),
    /// Между концами нет пути.
    NoRoute,
}

impl RouteError {
    /// Стабильный код ошибки для клиентов и тестов.
    pub fn code(&self) -> &'static str {
        match self {
            RouteError::EndpointNotFound(_) => "endpoint_not_found",
            RouteError::NoRoute => "no_route",
        }
    }
}

impl fmt::Display for RouteError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            RouteError::EndpointNotFound(label) => write!(f, "{label}: endpoints not found in graph"),
            RouteError::NoRoute => write!(f, "No route found between the two objects"),
        }
    }
}

impl std::error::Error for RouteError {}

/// Ошибка JSON-интерфейса: либо некорректный вход, либо ошибка маршрута.
#[derive(Debug)]
pub enum NavError {
    BadInput(String),
    Route(RouteError),
}

impl fmt::Display for NavError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            NavError::BadInput(m) => write!(f, "bad input: {m}"),
            NavError::Route(e) => e.fmt(f),
        }
    }
}

impl std::error::Error for NavError {}

/// Готовый к запросам граф. Строится один раз (по набору структур) и переиспользуется; запросы его не меняют,
/// поэтому один `Engine` можно безопасно использовать из нескольких потоков.
pub struct Engine {
    graph: Graph,
}

impl Engine {
    /// Сливает структуры в один граф (дубли узлов/рёбер по id отбрасываются).
    pub fn new(exports: &[Export]) -> Engine {
        Engine { graph: Graph::build(exports) }
    }

    /// Принимает JSON-массив структур (или одну структуру).
    pub fn from_json(json: &str) -> Result<Engine, NavError> {
        #[derive(serde::Deserialize)]
        #[serde(untagged)]
        enum Input {
            Many(Vec<Export>),
            One(Box<Export>),
        }
        let exports = match serde_json::from_str::<Input>(json).map_err(|e| NavError::BadInput(e.to_string()))? {
            Input::Many(v) => v,
            Input::One(e) => vec![*e],
        };
        Ok(Engine::new(&exports))
    }

    /// Число узлов в графе.
    pub fn node_count(&self) -> usize {
        self.graph.nodes.len()
    }

    /// JSON-вариант `route` для привязок к другим языкам: запрос и ответ — строки.
    pub fn route_json(&self, query_json: &str) -> Result<String, NavError> {
        let query: Query = serde_json::from_str(query_json).map_err(|e| NavError::BadInput(e.to_string()))?;
        let route = self.route(&query).map_err(NavError::Route)?;
        serde_json::to_string(&route).map_err(|e| NavError::BadInput(e.to_string()))
    }

    pub fn route(&self, q: &Query) -> Result<Route, RouteError> {
        let g = &self.graph;
        let mut starts = self.endpoint_nodes(&q.from);
        let mut ends = self.endpoint_nodes(&q.to);
        starts.retain(|s| g.nodes.contains_key(s));
        ends.retain(|e| g.nodes.contains_key(e));
        if starts.is_empty() {
            return Err(RouteError::EndpointNotFound("from"));
        }
        if ends.is_empty() {
            return Err(RouteError::EndpointNotFound("to"));
        }

        // Filter a request-local view; the cached graph remains unchanged.
        let filtered;
        let adjacency = if q.exclude_stairs {
            starts.retain(|id| !g.stairs_ids.contains(id));
            ends.retain(|id| !g.stairs_ids.contains(id));
            if starts.is_empty() || ends.is_empty() {
                return Err(RouteError::NoRoute);
            }
            filtered = g.adjacency.iter()
                .filter(|(id, _)| !g.stairs_ids.contains(id))
                .map(|(&id, ns)| (id, ns.iter().copied()
                    .filter(|(v, _)| !g.stairs_ids.contains(v)).collect()))
                .collect();
            &filtered
        } else {
            &g.adjacency
        };
        let penalty = (q.avoid_stairs && !g.stairs_ids.is_empty())
            .then(|| Penalty { ids: &g.stairs_ids, amount: STAIRS_AVOID_PENALTY });
        let (mut total, path) = dijkstra(adjacency, &starts, &ends, penalty.as_ref()).ok_or(RouteError::NoRoute)?;

        if q.avoid_stairs {
            // В стоимости Дейкстры сидит штраф за лестницы; сообщаем реальную длину (те же стоимости рёбер, что у шагов).
            total = path.windows(2).map(|w| g.edge_cost(w[0], w[1])).sum();
        }

        let steps = steps::build_steps(g, &path);
        let segments = self.build_segments(&path);
        let (from_object_id, from_node_id) = split(&q.from);
        let (to_object_id, to_node_id) = split(&q.to);
        Ok(Route {
            from_object_id,
            to_object_id,
            from_node_id,
            to_node_id,
            total_distance: util::round1(total),
            steps,
            segments,
        })
    }

    fn endpoint_nodes(&self, e: &Endpoint) -> Vec<i64> {
        match e {
            Endpoint::Node { id } => vec![*id],
            Endpoint::Object { id } => self.graph.objects.get(id).cloned().unwrap_or_default(),
            Endpoint::Nodes { ids } => ids.clone(),
        }
    }

    /// Подряд идущие узлы одного плана – один сегмент с ломаной (между узлами вставляются путевые точки рёбер).
    fn build_segments(&self, path: &[i64]) -> Vec<Segment> {
        let g = &self.graph;
        let polyline = |nodes: &[&graph::Node]| -> Vec<Point> {
            let Some(first) = nodes.first() else { return vec![] };
            let mut pts = vec![Point { x: first.x, y: first.y }];
            for w in nodes.windows(2) {
                let (a, b) = (w[0].id, w[1].id);
                if let Some(wps) = g.edge_waypoints.get(&(a, b)) {
                    pts.extend(wps.iter().map(|p| Point { x: p.x, y: p.y }));
                } else if let Some(wps) = g.edge_waypoints.get(&(b, a)) {
                    pts.extend(wps.iter().rev().map(|p| Point { x: p.x, y: p.y }));
                }
                pts.push(Point { x: w[1].x, y: w[1].y });
            }
            pts
        };
        let make = |plan_id: i64, floor_id: i64, floor_name: &str, nodes: &[&graph::Node]| -> Segment {
            let meta = g.plans.get(&plan_id);
            let empty = PlanMeta { photo_url: None, image_pixel_width: None, image_pixel_height: None, real_width: None };
            let meta = meta.unwrap_or(&empty);
            Segment {
                plan_id,
                floor_id,
                floor_name: floor_name.to_string(),
                plan_photo_url: meta.photo_url.clone(),
                image_pixel_width: meta.image_pixel_width,
                image_pixel_height: meta.image_pixel_height,
                polyline: polyline(nodes),
                real_width: meta.real_width,
            }
        };

        let first = &g.nodes[&path[0]];
        let (mut cur_plan, mut cur_floor_id, mut cur_floor) = (first.plan_id, first.floor_id, first.floor_name.clone());
        let mut cur_nodes: Vec<&graph::Node> = Vec::new();
        let mut segments = Vec::new();
        for nid in path {
            let node = &g.nodes[nid];
            if node.plan_id != cur_plan {
                segments.push(make(cur_plan, cur_floor_id, &cur_floor, &cur_nodes));
                cur_plan = node.plan_id;
                cur_floor_id = node.floor_id;
                cur_floor = node.floor_name.clone();
                cur_nodes.clear();
            }
            cur_nodes.push(node);
        }
        segments.push(make(cur_plan, cur_floor_id, &cur_floor, &cur_nodes));
        segments
    }
}

fn split(e: &Endpoint) -> (Option<i64>, Option<i64>) {
    match e {
        Endpoint::Object { id } => (Some(*id), None),
        Endpoint::Node { id } => (None, Some(*id)),
        Endpoint::Nodes { .. } => (None, None),
    }
}
