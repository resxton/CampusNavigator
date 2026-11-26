//! Python-привязка: граф строится один раз из JSON, запросы — JSON-строками (граница ядра — данные).
//!
//!     import navcore, json
//!     engine = navcore.Engine(json.dumps(exports))
//!     route = json.loads(engine.route(json.dumps({"from": {...}, "to": {...}, "avoid_stairs": False})))
//!
//! Ошибки маршрута — `navcore.RouteError` (атрибут `code`: endpoint_not_found | no_route), плохой вход — `ValueError`.

use pyo3::create_exception;
use pyo3::exceptions::{PyException, PyValueError};
use pyo3::prelude::*;

create_exception!(navcore, RouteError, PyException);

#[pyclass(frozen)]
struct Engine {
    inner: navcore_engine::Engine,
}

#[pymethods]
impl Engine {
    #[new]
    fn new(exports_json: &str) -> PyResult<Self> {
        let inner = navcore_engine::Engine::from_json(exports_json).map_err(|e| PyValueError::new_err(e.to_string()))?;
        Ok(Engine { inner })
    }

    fn node_count(&self) -> usize {
        self.inner.node_count()
    }

    /// Освобождает GIL на время поиска пути.
    fn route(&self, py: Python<'_>, query_json: &str) -> PyResult<String> {
        py.allow_threads(|| self.inner.route_json(query_json)).map_err(|e| match e {
            navcore_engine::NavError::BadInput(m) => PyValueError::new_err(m),
            navcore_engine::NavError::Route(r) => RouteError::new_err((r.code(), r.to_string())),
        })
    }
}

#[pymodule]
fn navcore(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Engine>()?;
    m.add("RouteError", m.py().get_type::<RouteError>())?;
    m.add("ENGINE_VERSION", navcore_engine::ENGINE_VERSION)?;
    Ok(())
}
