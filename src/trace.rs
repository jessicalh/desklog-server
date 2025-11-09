// Trace correlation system for HLS debugging
// Provides millisecond-precision timing correlation between client and server events

use serde::{Deserialize, Serialize};
use std::sync::Arc;
use rusqlite::{Connection, params, Result as SqliteResult};
use std::sync::Mutex;
use tracing::{debug, error, info};

/// A single trace event from client or server
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TraceEvent {
    pub trace_id: String,
    pub span_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub parent_span_id: Option<String>,
    pub timestamp_ms: i64,
    pub source: String,        // "client", "server", "ios_player", etc.
    pub component: String,      // "hls_player", "segment_loader", etc.
    pub event: String,          // "segment_request", "decode_started", etc.
    #[serde(default = "default_level")]
    pub level: String,          // "info", "warn", "error"
    #[serde(default)]
    pub data: serde_json::Value, // Flexible payload
}

fn default_level() -> String {
    "info".to_string()
}

impl TraceEvent {
    pub fn new(trace_id: String, source: String, component: String, event: String) -> Self {
        Self {
            trace_id,
            span_id: generate_span_id(),
            parent_span_id: None,
            timestamp_ms: current_timestamp_ms(),
            source,
            component,
            event,
            level: "info".to_string(),
            data: serde_json::Value::Null,
        }
    }

    pub fn with_data(mut self, data: serde_json::Value) -> Self {
        self.data = data;
        self
    }

    pub fn with_parent(mut self, parent_span_id: String) -> Self {
        self.parent_span_id = Some(parent_span_id);
        self
    }
}

/// Trace storage using SQLite
pub struct TraceStore {
    db: Arc<Mutex<Connection>>,
}

impl TraceStore {
    pub fn new(db_path: &str) -> SqliteResult<Self> {
        let conn = Connection::open(db_path)?;

        // Create traces table
        conn.execute(
            "CREATE TABLE IF NOT EXISTS traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trace_id TEXT NOT NULL,
                span_id TEXT NOT NULL,
                parent_span_id TEXT,
                timestamp_ms INTEGER NOT NULL,
                source TEXT NOT NULL,
                component TEXT NOT NULL,
                event TEXT NOT NULL,
                level TEXT NOT NULL,
                data TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )",
            [],
        )?;

        // Create indexes for efficient queries
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_trace_id ON traces(trace_id)",
            [],
        )?;

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_timestamp ON traces(timestamp_ms)",
            [],
        )?;

        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_source ON traces(source)",
            [],
        )?;

        info!("Trace store initialized at {}", db_path);

        Ok(Self {
            db: Arc::new(Mutex::new(conn)),
        })
    }

    /// Store a trace event
    pub fn store_event(&self, event: &TraceEvent) -> SqliteResult<()> {
        let db = self.db.lock().unwrap();

        let data_str = serde_json::to_string(&event.data).unwrap_or_default();

        db.execute(
            "INSERT INTO traces (trace_id, span_id, parent_span_id, timestamp_ms,
                                source, component, event, level, data)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
            params![
                &event.trace_id,
                &event.span_id,
                &event.parent_span_id,
                &event.timestamp_ms,
                &event.source,
                &event.component,
                &event.event,
                &event.level,
                &data_str,
            ],
        )?;

        debug!("Stored trace event: {} / {} / {}",
               event.trace_id, event.source, event.event);

        Ok(())
    }

    /// Store multiple trace events in a single transaction (MUCH faster under load)
    pub fn store_events_batch(&self, events: &[TraceEvent]) -> SqliteResult<()> {
        if events.is_empty() {
            return Ok(());
        }

        let mut db = self.db.lock().unwrap();

        // Start transaction
        let tx = db.transaction()?;

        {
            let mut stmt = tx.prepare(
                "INSERT INTO traces (trace_id, span_id, parent_span_id, timestamp_ms,
                                    source, component, event, level, data)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)"
            )?;

            for event in events {
                let data_str = serde_json::to_string(&event.data).unwrap_or_default();

                stmt.execute(params![
                    &event.trace_id,
                    &event.span_id,
                    &event.parent_span_id,
                    &event.timestamp_ms,
                    &event.source,
                    &event.component,
                    &event.event,
                    &event.level,
                    &data_str,
                ])?;
            }
        }

        // Commit transaction
        tx.commit()?;

        debug!("Stored batch of {} trace events", events.len());

        Ok(())
    }

    /// Get all events for a specific trace_id, ordered by timestamp
    pub fn get_trace(&self, trace_id: &str) -> SqliteResult<Vec<TraceEvent>> {
        let db = self.db.lock().unwrap();

        let mut stmt = db.prepare(
            "SELECT trace_id, span_id, parent_span_id, timestamp_ms,
                    source, component, event, level, data
             FROM traces
             WHERE trace_id = ?1
             ORDER BY timestamp_ms ASC"
        )?;

        let events = stmt.query_map([trace_id], |row| {
            let data_str: String = row.get(8)?;
            let data = serde_json::from_str(&data_str).unwrap_or(serde_json::Value::Null);

            Ok(TraceEvent {
                trace_id: row.get(0)?,
                span_id: row.get(1)?,
                parent_span_id: row.get(2)?,
                timestamp_ms: row.get(3)?,
                source: row.get(4)?,
                component: row.get(5)?,
                event: row.get(6)?,
                level: row.get(7)?,
                data,
            })
        })?
        .collect::<Result<Vec<_>, _>>()?;

        Ok(events)
    }

    /// Get traces within a time range
    pub fn get_traces_in_range(
        &self,
        start_ms: i64,
        end_ms: i64,
        source_filter: Option<&str>,
    ) -> SqliteResult<Vec<String>> {
        let db = self.db.lock().unwrap();

        let query = if let Some(source) = source_filter {
            format!(
                "SELECT DISTINCT trace_id FROM traces
                 WHERE timestamp_ms BETWEEN {} AND {} AND source = '{}'
                 ORDER BY timestamp_ms DESC
                 LIMIT 100",
                start_ms, end_ms, source
            )
        } else {
            format!(
                "SELECT DISTINCT trace_id FROM traces
                 WHERE timestamp_ms BETWEEN {} AND {}
                 ORDER BY timestamp_ms DESC
                 LIMIT 100",
                start_ms, end_ms
            )
        };

        let mut stmt = db.prepare(&query)?;
        let trace_ids = stmt
            .query_map([], |row| row.get(0))?
            .collect::<Result<Vec<_>, _>>()?;

        Ok(trace_ids)
    }

    /// Get trace timeline data (for visualization)
    pub fn get_trace_timeline(&self, trace_id: &str) -> SqliteResult<TraceTimeline> {
        let events = self.get_trace(trace_id)?;

        if events.is_empty() {
            return Ok(TraceTimeline {
                trace_id: trace_id.to_string(),
                start_ms: 0,
                duration_ms: 0,
                events: vec![],
                sources: vec![],
                components: vec![],
            });
        }

        let start_ms = events.first().unwrap().timestamp_ms;
        let end_ms = events.last().unwrap().timestamp_ms;
        let duration_ms = end_ms - start_ms;

        // Collect unique sources and components
        let mut sources: Vec<String> = events
            .iter()
            .map(|e| e.source.clone())
            .collect::<std::collections::HashSet<_>>()
            .into_iter()
            .collect();
        sources.sort();

        let mut components: Vec<String> = events
            .iter()
            .map(|e| e.component.clone())
            .collect::<std::collections::HashSet<_>>()
            .into_iter()
            .collect();
        components.sort();

        // Convert events to timeline format (relative timestamps)
        let timeline_events: Vec<TimelineEvent> = events
            .iter()
            .map(|e| TimelineEvent {
                span_id: e.span_id.clone(),
                parent_span_id: e.parent_span_id.clone(),
                offset_ms: e.timestamp_ms - start_ms,
                source: e.source.clone(),
                component: e.component.clone(),
                event: e.event.clone(),
                level: e.level.clone(),
                data: e.data.clone(),
            })
            .collect();

        Ok(TraceTimeline {
            trace_id: trace_id.to_string(),
            start_ms,
            duration_ms,
            events: timeline_events,
            sources,
            components,
        })
    }

    /// Clear old traces (older than days)
    pub fn clear_old_traces(&self, days: i64) -> SqliteResult<usize> {
        let db = self.db.lock().unwrap();
        let cutoff_ms = current_timestamp_ms() - (days * 24 * 60 * 60 * 1000);

        db.execute(
            "DELETE FROM traces WHERE timestamp_ms < ?1",
            params![cutoff_ms],
        )
    }

    /// Get statistics
    pub fn get_stats(&self) -> SqliteResult<TraceStats> {
        let db = self.db.lock().unwrap();

        let total_events: i64 = db.query_row(
            "SELECT COUNT(*) FROM traces",
            [],
            |row| row.get(0),
        )?;

        let total_traces: i64 = db.query_row(
            "SELECT COUNT(DISTINCT trace_id) FROM traces",
            [],
            |row| row.get(0),
        )?;

        let unique_sources: i64 = db.query_row(
            "SELECT COUNT(DISTINCT source) FROM traces",
            [],
            |row| row.get(0),
        )?;

        Ok(TraceStats {
            total_events: total_events as usize,
            total_traces: total_traces as usize,
            unique_sources: unique_sources as usize,
        })
    }
}

/// Timeline representation of a trace (for visualization)
#[derive(Debug, Serialize, Deserialize)]
pub struct TraceTimeline {
    pub trace_id: String,
    pub start_ms: i64,
    pub duration_ms: i64,
    pub events: Vec<TimelineEvent>,
    pub sources: Vec<String>,
    pub components: Vec<String>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct TimelineEvent {
    pub span_id: String,
    pub parent_span_id: Option<String>,
    pub offset_ms: i64,  // Relative to trace start
    pub source: String,
    pub component: String,
    pub event: String,
    pub level: String,
    pub data: serde_json::Value,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct TraceStats {
    pub total_events: usize,
    pub total_traces: usize,
    pub unique_sources: usize,
}

/// Generate a unique span ID
fn generate_span_id() -> String {
    use std::sync::atomic::{AtomicU64, Ordering};
    static COUNTER: AtomicU64 = AtomicU64::new(1);

    let count = COUNTER.fetch_add(1, Ordering::Relaxed);
    let timestamp = current_timestamp_ms();

    format!("span_{}_{:016x}", timestamp, count)
}

/// Get current timestamp in milliseconds
fn current_timestamp_ms() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_millis() as i64
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_trace_event_creation() {
        let event = TraceEvent::new(
            "test_trace_1".to_string(),
            "client".to_string(),
            "player".to_string(),
            "started".to_string(),
        );

        assert_eq!(event.trace_id, "test_trace_1");
        assert_eq!(event.source, "client");
        assert_eq!(event.component, "player");
        assert_eq!(event.event, "started");
    }

    #[test]
    fn test_trace_store() -> SqliteResult<()> {
        let store = TraceStore::new(":memory:")?;

        let event = TraceEvent::new(
            "trace_1".to_string(),
            "client".to_string(),
            "player".to_string(),
            "segment_request".to_string(),
        )
        .with_data(serde_json::json!({"url": "/seg_1.ts"}));

        store.store_event(&event)?;

        let events = store.get_trace("trace_1")?;
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].event, "segment_request");

        Ok(())
    }

    #[test]
    fn test_trace_timeline() -> SqliteResult<()> {
        let store = TraceStore::new(":memory:")?;

        // Add multiple events
        for i in 0..5 {
            let event = TraceEvent::new(
                "trace_timeline".to_string(),
                if i % 2 == 0 { "client" } else { "server" }.to_string(),
                "test".to_string(),
                format!("event_{}", i),
            );
            store.store_event(&event)?;
        }

        let timeline = store.get_trace_timeline("trace_timeline")?;

        assert_eq!(timeline.events.len(), 5);
        assert!(timeline.duration_ms >= 0);
        assert!(timeline.sources.contains(&"client".to_string()));
        assert!(timeline.sources.contains(&"server".to_string()));

        Ok(())
    }
}
