//! Данные на входе и выходе ядра. Формат входа — тот же `OfflineExport`, что отдаёт сервер
//! (`/mobile/offline/export`) и хранит приложение; формат выхода — `RouteData` (сервер строит из него `RouteResponse`).

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Deserialize, Serialize)]
pub struct Point {
    pub x: f64,
    pub y: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Deserialize, Serialize)]
pub struct GeoPoint {
    pub lat: f64,
    pub lon: f64,
}

// ── Вход ────────────────────────────────────────────────────────────────────

/// Одна скачанная структура (корпус/строение). Несколько структур сливаются в один граф.
#[derive(Debug, Clone, Deserialize)]
pub struct Export {
    #[serde(default)]
    pub structure_id: i64,
    pub structure_name: String,
    pub building_name: String,
    #[serde(default)]
    pub campus_name: String,
    #[serde(default)]
    pub floors: Vec<Floor>,
    #[serde(default)]
    pub nav_nodes: Vec<NavNode>,
    #[serde(default)]
    pub nav_edges: Vec<NavEdge>,
    /// Рёбра через границу структуры (второй конец в другой структуре).
    #[serde(default)]
    pub cross_structure_edges: Vec<NavEdge>,
    #[serde(default)]
    pub objects: Vec<ObjectEntries>,
    #[serde(default)]
    pub outdoor_links: Vec<OutdoorLink>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Floor {
    pub id: i64,
    pub name: String,
    #[serde(default)]
    pub sort_order: i64,
    /// Числовой уровень этажа (Floor.level); None у старых данных.
    #[serde(default)]
    pub level: Option<f64>,
    #[serde(default)]
    pub plan: Option<Plan>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Plan {
    pub id: i64,
    #[serde(default)]
    pub photo_url: Option<String>,
    #[serde(default)]
    pub real_width: Option<f64>,
    #[serde(default)]
    pub image_pixel_width: Option<f64>,
    #[serde(default)]
    pub image_pixel_height: Option<f64>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct NavNode {
    pub id: i64,
    pub plan_id: i64,
    pub x: f64,
    pub y: f64,
    #[serde(default)]
    pub name: Option<String>,
    pub node_type: String,
    #[serde(default)]
    pub lat: Option<f64>,
    #[serde(default)]
    pub lon: Option<f64>,
    #[serde(default)]
    pub shaft_id: Option<i64>,
    /// "outside" (на улицу) или "inside" (дворовый); нет поля = "outside".
    #[serde(default)]
    pub exit_zone: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct NavEdge {
    pub id: i64,
    pub from_node_id: i64,
    pub to_node_id: i64,
    pub distance: f64,
    pub weight: f64,
    #[serde(default)]
    pub waypoints: Option<Vec<Point>>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ObjectEntries {
    pub id: i64,
    #[serde(default)]
    pub entry_node_ids: Vec<i64>,
}

/// Пешеходный переход между двумя выходами (пара неупорядоченная; `path` — от `from` к `to`).
#[derive(Debug, Clone, Deserialize)]
pub struct OutdoorLink {
    pub from_node_id: i64,
    pub to_node_id: i64,
    pub distance_m: f64,
    #[serde(default)]
    pub blocked: bool,
    #[serde(default)]
    pub path: Option<Vec<GeoPoint>>,
}

/// Запрос маршрута.
#[derive(Debug, Clone, Deserialize)]
pub struct Query {
    pub from: Endpoint,
    pub to: Endpoint,
    #[serde(default)]
    pub avoid_stairs: bool,
    /// Strict restriction: no stairs nodes may appear in the route.
    #[serde(default)]
    pub exclude_stairs: bool,
}

/// Конец маршрута: помещение (у него могут быть несколько входов) или отдельный узел (например, вход в здание).
#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase")]
pub enum Endpoint {
    Node { id: i64 },
    Object { id: i64 },
    /// Готовый список узлов-входов (вызывающий сам разрешил помещение в узлы).
    Nodes { ids: Vec<i64> },
}

// ── Выход ───────────────────────────────────────────────────────────────────

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Step {
    pub step: u32,
    pub instruction: String,
    pub direction: String,
    /// Расстояние от этого шага до следующего (у последнего 0).
    pub distance_m: f64,
    pub node_id: i64,
    pub node_type: String,
    pub node_name: Option<String>,
    pub plan_id: i64,
    pub floor_name: String,
    pub x: f64,
    pub y: f64,
    pub lat: Option<f64>,
    pub lon: Option<f64>,
    pub building_name: String,
    /// Пешеходный путь по улице от этого выхода к следующему (только у выхода перед уличным участком).
    pub outdoor_path: Option<Vec<GeoPoint>>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Segment {
    pub plan_id: i64,
    pub floor_id: i64,
    pub floor_name: String,
    pub plan_photo_url: Option<String>,
    pub image_pixel_width: Option<f64>,
    pub image_pixel_height: Option<f64>,
    pub polyline: Vec<Point>,
    /// Реальная ширина плана в метрах (клиент по ней выбирает начальный зум).
    pub real_width: Option<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Route {
    pub from_object_id: Option<i64>,
    pub to_object_id: Option<i64>,
    pub from_node_id: Option<i64>,
    pub to_node_id: Option<i64>,
    pub total_distance: f64,
    pub steps: Vec<Step>,
    pub segments: Vec<Segment>,
}
