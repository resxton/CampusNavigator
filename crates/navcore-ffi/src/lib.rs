//! Привязки для Swift/Kotlin: граф строится один раз из JSON структур, запросы и ответы — JSON-строки
//! (граница ядра — данные, поэтому поверхность привязки минимальна и не меняется при добавлении полей).

use std::fmt;
use std::sync::Arc;

uniffi::setup_scaffolding!();

#[derive(Debug, uniffi::Error)]
pub enum NavFfiError {
    /// Конец маршрута не найден в графе; `label` — "from" или "to".
    EndpointNotFound { label: String },
    NoRoute,
    BadInput { message: String },
}

impl fmt::Display for NavFfiError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            NavFfiError::EndpointNotFound { label } => write!(f, "{label}: endpoints not found in graph"),
            NavFfiError::NoRoute => write!(f, "No route found between the two objects"),
            NavFfiError::BadInput { message } => write!(f, "bad input: {message}"),
        }
    }
}

impl std::error::Error for NavFfiError {}

#[derive(uniffi::Object)]
pub struct NavEngine {
    inner: navcore_engine::Engine,
}

#[uniffi::export]
impl NavEngine {
    /// `exports_json` — JSON-массив структур (формат `/mobile/offline/export`).
    #[uniffi::constructor]
    pub fn new(exports_json: String) -> Result<Arc<Self>, NavFfiError> {
        let inner = navcore_engine::Engine::from_json(&exports_json).map_err(map_error)?;
        Ok(Arc::new(NavEngine { inner }))
    }

    pub fn node_count(&self) -> u64 {
        self.inner.node_count() as u64
    }

    /// Запрос `{"from": {...}, "to": {...}, "avoid_stairs": bool}` → маршрут JSON.
    pub fn route(&self, query_json: String) -> Result<String, NavFfiError> {
        self.inner.route_json(&query_json).map_err(map_error)
    }
}

#[uniffi::export]
pub fn engine_version() -> u32 {
    navcore_engine::ENGINE_VERSION
}

fn map_error(e: navcore_engine::NavError) -> NavFfiError {
    use navcore_engine::{NavError, RouteError};
    match e {
        NavError::BadInput(message) => NavFfiError::BadInput { message },
        NavError::Route(RouteError::EndpointNotFound(label)) => NavFfiError::EndpointNotFound { label: label.to_string() },
        NavError::Route(RouteError::NoRoute) => NavFfiError::NoRoute,
    }
}
