//! Шаги маршрута из пути по графу (перенос `routing._build_steps`): схлопывание коридоров по поворотам, тексты,
//! направления, лестницы/лифты (старт, транзит, «просто на пути»), уличные участки.

use crate::graph::{is_inter_floor, levels, Graph, Node};
use crate::model::{GeoPoint, Step};
use crate::util::{py_sum, round1, round_int};

pub const DIR_DESTINATION: &str = "destination";
pub const DIR_STRAIGHT: &str = "straight";
pub const DIR_TURN_LEFT: &str = "turn_left";
pub const DIR_TURN_RIGHT: &str = "turn_right";
pub const DIR_STAIRS_UP: &str = "stairs_up";
pub const DIR_STAIRS_DOWN: &str = "stairs_down";
pub const DIR_ELEVATOR_UP: &str = "elevator_up";
pub const DIR_ELEVATOR_DOWN: &str = "elevator_down";
pub const DIR_EXIT: &str = "exit";
pub const DIR_TOILET: &str = "toilet";
pub const DIR_PASSAGE: &str = "passage";

/// Угол поворота в узле `cur` (пришли из `prev`, идём в `nxt`). Ось Y картинки направлена вниз: положительное
/// векторное произведение — поворот направо.
fn turn_direction(prev: &Node, cur: &Node, nxt: &Node) -> &'static str {
    let (ax, ay) = (cur.x - prev.x, cur.y - prev.y);
    let (bx, by) = (nxt.x - cur.x, nxt.y - cur.y);
    let (la, lb) = (ax.hypot(ay), bx.hypot(by));
    if la < 1e-4 || lb < 1e-4 {
        return DIR_STRAIGHT;
    }
    let cos_a = ((ax * bx + ay * by) / (la * lb)).clamp(-1.0, 1.0);
    let angle_deg = cos_a.acos().to_degrees();
    if angle_deg < 35.0 {
        return DIR_STRAIGHT;
    }
    let cross = ax * by - ay * bx;
    if cross > 0.0 {
        DIR_TURN_RIGHT
    } else {
        DIR_TURN_LEFT
    }
}

fn vertical_direction(cur: &Node, nxt: &Node, is_elevator: bool) -> &'static str {
    let (lc, ln) = levels(cur, nxt);
    let up = ln > lc;
    match (is_elevator, up) {
        (true, true) => DIR_ELEVATOR_UP,
        (true, false) => DIR_ELEVATOR_DOWN,
        (false, true) => DIR_STAIRS_UP,
        (false, false) => DIR_STAIRS_DOWN,
    }
}

/// Пришли в `node` по виртуальному ребру между этажами (шахта или то же название)?
fn came_from_other_floor(node: &Node, prev: Option<&Node>) -> bool {
    let Some(prev) = prev else { return false };
    prev.node_type == node.node_type
        && prev.plan_id != node.plan_id
        && is_inter_floor(&node.node_type)
        && ((prev.shaft_id.is_some() && prev.shaft_id == node.shaft_id) || prev.name == node.name)
}

/// Уличный участок: соседние в маршруте выходы на РАЗНЫХ планах (уличные рёбра строятся только так).
fn street_hop(a: &Node, b: &Node) -> bool {
    a.node_type == "exit" && b.node_type == "exit" && a.plan_id != b.plan_id
}

/// Индекс последнего узла непрерывной цепочки лестница→лестница (лифт→лифт) через этажи, начиная с `i`.
fn vertical_run_end(pwc: &[(&Node, f64)], i: usize) -> usize {
    let mut j = i;
    while j + 1 < pwc.len() && came_from_other_floor(pwc[j + 1].0, Some(pwc[j].0)) {
        j += 1;
    }
    j
}

fn on_floor(floor_name: &str) -> String {
    if floor_name.is_empty() {
        String::new()
    } else {
        format!(" на {floor_name}")
    }
}

/// Направление от `origin` к ближайшей группе коридорных узлов впереди.
fn look_ahead_direction(origin: &Node, rest: &[(&Node, f64)]) -> &'static str {
    let Some(first) = rest.iter().position(|(n, _)| n.node_type == "corridor") else {
        return DIR_STRAIGHT;
    };
    let mut j = first;
    while j < rest.len() && rest[j].0.node_type == "corridor" {
        j += 1;
    }
    if j >= rest.len() {
        return DIR_STRAIGHT;
    }
    turn_direction(origin, rest[first].0, rest[j].0)
}

fn mk(step: u32, node: &Node, instruction: String, direction: &str, distance: f64, outdoor: Option<Vec<GeoPoint>>) -> Step {
    Step {
        step,
        instruction,
        direction: direction.to_string(),
        distance_m: distance,
        node_id: node.id,
        node_type: node.node_type.clone(),
        node_name: node.name.clone(),
        plan_id: node.plan_id,
        floor_name: node.floor_name.clone(),
        x: node.x,
        y: node.y,
        lat: node.lat,
        lon: node.lon,
        building_name: node.building_name.clone(),
        outdoor_path: outdoor,
    }
}

fn name_of(node: &Node) -> &str {
    node.name.as_deref().unwrap_or("")
}

pub(crate) fn build_steps(graph: &Graph, path: &[i64]) -> Vec<Step> {
    // каждый узел в паре со стоимостью ребра до СЛЕДУЮЩЕГО узла пути
    let pwc: Vec<(&Node, f64)> = (0..path.len())
        .map(|i| {
            let cost = if i + 1 < path.len() { graph.edge_cost(path[i], path[i + 1]) } else { 0.0 };
            (&graph.nodes[&path[i]], cost)
        })
        .collect();

    let mut result: Vec<Step> = Vec::new();
    let mut step_num: u32 = 1;
    let n = pwc.len();
    let mut i = 0usize;

    while i < n {
        let (node, cost_forward) = pwc[i];
        let is_first = i == 0;
        let is_last = i == n - 1;
        let prev_node = if i > 0 { Some(pwc[i - 1].0) } else { None };
        let next_node = if i < n - 1 { Some(pwc[i + 1].0) } else { None };
        let ty = node.node_type.as_str();

        // ── Старт ───────────────────────────────────────────────────────────
        // Старт на лестнице/лифте/переходе с продолжением на другой этаж/строение идёт обычной веткой типа
        // («Поднимитесь…», «Перейдите…»), иначе пользователю не сказали бы ехать.
        let start_departs = is_first
            && matches!(ty, "stairs" | "elevator" | "passage")
            && next_node.is_some_and(|nx| nx.plan_id != node.plan_id);
        if is_first && !start_departs {
            let name = name_of(node);
            let direction = look_ahead_direction(node, &pwc[i + 1..]);
            let mut step_dist = round1(cost_forward);
            let mut step_path: Option<Vec<GeoPoint>> = None;
            let instr = match ty {
                "exit" => {
                    // Старт на выходе: человек стоит у двери СНАРУЖИ — «войдите» (или сразу идёт по улице к следующему выходу).
                    match next_node {
                        Some(nx) if street_hop(node, nx) => {
                            let nxt = name_of(nx);
                            let mut s = if nxt.is_empty() {
                                "Идите по улице до следующего выхода".to_string()
                            } else {
                                format!("Идите по улице до «{nxt}»")
                            };
                            if let Some((dist, path)) = graph.outdoor_paths.get(&(node.id, nx.id)) {
                                step_dist = round1(*dist); // реальная длина, без штрафа «лучше внутри»
                                step_path = if path.is_empty() { None } else { Some(path.clone()) };
                                s += &format!(" (~{} м)", round_int(*dist));
                            }
                            s
                        }
                        _ => {
                            if name.is_empty() {
                                "Войдите в здание".to_string()
                            } else {
                                format!("Войдите в здание через {name}")
                            }
                        }
                    }
                }
                "room" => {
                    if name.is_empty() {
                        "Начните маршрут".to_string()
                    } else {
                        format!("Выйдите из {name}")
                    }
                }
                "stairs" => "Выйдите из лестничной клетки".to_string(),
                "elevator" => "Выйдите из лифта".to_string(),
                "toilet" => "Выйдите из туалета".to_string(),
                _ => "Начните маршрут".to_string(),
            };
            result.push(mk(step_num, node, instr, direction, step_dist, step_path));
            step_num += 1;
            i += 1;
            continue;
        }

        // ── Финиш ───────────────────────────────────────────────────────────
        if is_last {
            let name = name_of(node);
            let instr = match ty {
                // пришли по улице — «вы у цели», изнутри — «выйдите на улицу»
                "exit" => {
                    if prev_node.is_some_and(|p| street_hop(p, node)) {
                        if name.is_empty() { "Вы у цели".to_string() } else { format!("Вы у цели: {name}") }
                    } else if name.is_empty() {
                        "Выйдите на улицу".to_string()
                    } else {
                        format!("Выйдите на улицу через {name}")
                    }
                }
                "room" => {
                    if name.is_empty() { "Вы у цели".to_string() } else { format!("Войдите в {name}") }
                }
                _ => {
                    if name.is_empty() { "Вы у цели".to_string() } else { format!("Вы у цели: {name}") }
                }
            };
            result.push(mk(step_num, node, instr, DIR_DESTINATION, 0.0, None));
            i += 1;
            continue;
        }

        // ── Комната на пути ─────────────────────────────────────────────────
        if ty == "room" {
            let name = name_of(node);
            let instr = if name.is_empty() { "Продолжайте движение".to_string() } else { format!("Пройдите через {name}") };
            result.push(mk(step_num, node, instr, DIR_STRAIGHT, round1(cost_forward), None));
            step_num += 1;
            i += 1;
            continue;
        }

        // ── Коридор: подряд идущие узлы одного плана — шаги по поворотам ───────
        if ty == "corridor" {
            let mut run_end = i;
            while run_end < n - 1 && pwc[run_end].0.node_type == "corridor" && pwc[run_end].0.plan_id == node.plan_id {
                run_end += 1;
            }
            // коридорные узлы — pwc[i..run_end]; поворот ищем во внутренних узлах
            let mut turn_points: Vec<usize> = Vec::new();
            for k in (i + 1)..run_end.saturating_sub(1) {
                if turn_direction(pwc[k - 1].0, pwc[k].0, pwc[k + 1].0) != DIR_STRAIGHT {
                    turn_points.push(k);
                }
            }
            let mut seg_starts = vec![i];
            seg_starts.extend(&turn_points);
            let mut seg_prevs: Vec<Option<&Node>> = vec![prev_node];
            seg_prevs.extend(turn_points.iter().map(|&k| Some(pwc[k - 1].0)));
            let mut seg_ends = turn_points.clone();
            seg_ends.push(run_end);

            for ((seg_s, seg_prev), seg_e) in seg_starts.iter().zip(seg_prevs.iter()).zip(seg_ends.iter()) {
                let (seg_s, seg_e) = (*seg_s, *seg_e);
                let seg_dist: f64 = py_sum((seg_s..seg_e).map(|k| pwc[k].1));
                let seg_first = pwc[seg_s].0;
                // второй узел отрезка (или узел сразу после коридора) для направления
                let seg_second: Option<&Node> = if seg_s + 1 < seg_e {
                    Some(pwc[seg_s + 1].0)
                } else if run_end < n {
                    Some(pwc[run_end].0)
                } else {
                    None
                };
                let direction = match (seg_prev, seg_second) {
                    (Some(p), Some(s)) => turn_direction(p, seg_first, s),
                    _ => DIR_STRAIGHT,
                };
                let dist_str = if seg_dist >= 2.0 { format!(" ~{}м", round_int(seg_dist)) } else { String::new() };
                let instr = if direction == DIR_TURN_LEFT {
                    format!("Поверните налево и следуйте по коридору{dist_str}")
                } else if direction == DIR_TURN_RIGHT {
                    format!("Поверните направо и следуйте по коридору{dist_str}")
                } else {
                    format!("Следуйте прямо по коридору{dist_str}")
                };
                let mut st = mk(step_num, seg_first, instr, direction, round1(seg_dist), None);
                st.node_type = "corridor".to_string();
                result.push(st);
                step_num += 1;
            }
            i = run_end;
            continue;
        }

        // ── Лестница / лифт ─────────────────────────────────────────────────
        if ty == "stairs" || ty == "elevator" {
            let is_elevator = ty == "elevator";
            let arrived = came_from_other_floor(node, prev_node);
            let leaving = next_node.is_some_and(|nx| came_from_other_floor(nx, Some(node)));
            let mut vert_dist = round1(cost_forward);

            if arrived && leaving {
                // Транзитный этаж цепочки: ничего не говорим, подъём описан одним шагом до конечного этажа.
                i += 1;
                continue;
            }
            let (direction, instr): (&str, String) = if arrived {
                (
                    look_ahead_direction(node, &pwc[i + 1..]),
                    if is_elevator { "Выйдите из лифта" } else { "Выйдите из лестничной клетки" }.to_string(),
                )
            } else if leaving {
                let end = vertical_run_end(&pwc, i);
                let target = pwc[end].0;
                let direction = vertical_direction(node, target, is_elevator);
                let up = direction == DIR_STAIRS_UP || direction == DIR_ELEVATOR_UP;
                let verb = if up { "Поднимитесь" } else { "Спуститесь" };
                let how = if is_elevator { "на лифте" } else { "по лестнице" };
                vert_dist = round1(py_sum((i..end).map(|k| pwc[k].1)));
                (direction, format!("{verb} {how}{}", on_floor(&target.floor_name)))
            } else {
                // Лестничная клетка/лифт просто лежит на пути по этажу — не подъём.
                let base = if is_elevator { "Пройдите через лифт" } else { "Пройдите через лестничную клетку" };
                (DIR_STRAIGHT, format!("{base} {}", name_of(node)).trim().to_string())
            };
            result.push(mk(step_num, node, instr, direction, vert_dist, None));
            step_num += 1;
            i += 1;
            continue;
        }

        // ── Переход между строениями ────────────────────────────────────────
        if ty == "passage" {
            // came_from_other_floor для перехода всегда false (тип не лестница/лифт): ветки сохранены как в эталоне
            let arrived = came_from_other_floor(node, prev_node);
            let leaving = next_node.is_some_and(|nx| nx.plan_id != node.plan_id);
            if arrived && leaving {
                i += 1;
                continue;
            }
            let (direction, instr): (&str, String) = if arrived {
                (look_ahead_direction(node, &pwc[i + 1..]), format!("Вы перешли в {}", node.structure_name))
            } else if leaving {
                let dest = &next_node.expect("leaving").structure_name;
                (DIR_PASSAGE, format!("Перейдите через переход в {dest}"))
            } else {
                (DIR_PASSAGE, format!("Вы перешли в {}", node.structure_name))
            };
            result.push(mk(step_num, node, instr, direction, round1(cost_forward), None));
            step_num += 1;
            i += 1;
            continue;
        }

        // ── Туалет ──────────────────────────────────────────────────────────
        if ty == "toilet" {
            let instr = format!("Туалет {}", name_of(node)).trim().to_string();
            result.push(mk(step_num, node, instr, DIR_TOILET, round1(cost_forward), None));
            step_num += 1;
            i += 1;
            continue;
        }

        // ── Выход ───────────────────────────────────────────────────────────
        if ty == "exit" {
            let name = name_of(node);
            let hop_in = prev_node.is_some_and(|p| street_hop(p, node));
            let hop_out = next_node.is_some_and(|nx| street_hop(node, nx));
            let mut direction = DIR_EXIT;
            let mut instr = match (hop_in, hop_out) {
                (true, true) => {
                    if name.is_empty() { "Продолжайте по улице".to_string() } else { format!("Продолжайте по улице мимо «{name}»") }
                }
                (true, false) => {
                    if name.is_empty() { "Войдите в здание".to_string() } else { format!("Войдите в здание через {name}") }
                }
                (false, true) => {
                    if name.is_empty() { "Выйдите на улицу".to_string() } else { format!("Выйдите на улицу через {name}") }
                }
                (false, false) => {
                    // Выход как тамбур: заходим и продолжаем внутри — это не выход на улицу и не вход.
                    direction = DIR_STRAIGHT;
                    if name.is_empty() { "Продолжайте движение".to_string() } else { format!("Пройдите через {name}") }
                }
            };
            let mut step_dist = round1(cost_forward);
            let mut step_path: Option<Vec<GeoPoint>> = None;
            if hop_out {
                if let Some((dist, path)) = graph.outdoor_paths.get(&(node.id, next_node.expect("hop_out").id)) {
                    step_dist = round1(*dist); // реальная длина прогулки, без штрафа «лучше внутри»
                    step_path = if path.is_empty() { None } else { Some(path.clone()) };
                    instr += &format!(" (~{} м по улице)", round_int(*dist));
                }
            }
            result.push(mk(step_num, node, instr, direction, step_dist, step_path));
            step_num += 1;
            i += 1;
            continue;
        }

        // ── Неизвестный тип: пропускаем ─────────────────────────────────────
        i += 1;
    }
    result
}
