#![allow(clippy::multiple_crate_versions)] // Dependencies use different versions

mod logging;
mod trace;

use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;

use axum::{
    extract::{ws::WebSocket, Path, Query, WebSocketUpgrade},
    response::{IntoResponse, Json},
    routing::get,
    Router,
};
use config::{Config, ConfigError};
use futures::future;
use serde::{Deserialize, Serialize};
use serde_json::json;
use tokio::{
    net::{TcpListener, UdpSocket},
    signal,
    sync::broadcast,
    time::timeout,
};
use tower_http::cors::CorsLayer;
use tracing::{debug, error, info, warn};
use logging::init_logging_from_config;

// Create a UDP socket with SO_REUSEPORT for load distribution
#[cfg(unix)]
#[allow(clippy::cast_possible_truncation)] // socklen_t size is platform dependent
fn create_reuseport_udp_socket(addr: &str) -> Result<std::net::UdpSocket, Box<dyn std::error::Error>> {
    use socket2::{Domain, Protocol, Socket, Type};
    
    let socket = Socket::new(Domain::IPV4, Type::DGRAM, Some(Protocol::UDP))?;
    // Enable SO_REUSEPORT for load distribution across multiple sockets
    socket.set_reuse_address(true)?;
    #[cfg(target_os = "linux")]
    {
        use std::os::unix::io::AsRawFd;
        use std::mem;
        let fd = socket.as_raw_fd();
        let optval: libc::c_int = 1;
        let ret = unsafe {
            libc::setsockopt(
                fd,
                libc::SOL_SOCKET,
                libc::SO_REUSEPORT,
                (&raw const optval).cast::<libc::c_void>(),
                mem::size_of_val(&optval) as libc::socklen_t,
            )
        };
        if ret != 0 {
            return Err("Failed to set SO_REUSEPORT".into());
        }
    }
    let addr = addr.parse::<std::net::SocketAddr>()?;
    socket.bind(&addr.into())?;
    Ok(socket.into())
}

// Fallback for non-Unix systems
#[cfg(not(unix))]
fn create_reuseport_udp_socket(addr: &str) -> Result<std::net::UdpSocket, Box<dyn std::error::Error>> {
    Ok(std::net::UdpSocket::bind(addr)?)
}

#[derive(Debug, Clone)]
struct PerformanceMetrics {
    udp_packets_received: Arc<AtomicU64>,
    websocket_messages_received: Arc<AtomicU64>,
    http_messages_received: Arc<AtomicU64>,
    total_messages_processed: Arc<AtomicU64>,
    total_bytes_processed: Arc<AtomicU64>,
    last_report_time: Arc<AtomicU64>,
    last_report_messages: Arc<AtomicU64>,
}

impl PerformanceMetrics {
    fn new() -> Self {
        use std::time::{SystemTime, UNIX_EPOCH};
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs();
        Self {
            udp_packets_received: Arc::new(AtomicU64::new(0)),
            websocket_messages_received: Arc::new(AtomicU64::new(0)),
            http_messages_received: Arc::new(AtomicU64::new(0)),
            total_messages_processed: Arc::new(AtomicU64::new(0)),
            total_bytes_processed: Arc::new(AtomicU64::new(0)),
            last_report_time: Arc::new(AtomicU64::new(now)),
            last_report_messages: Arc::new(AtomicU64::new(0)),
        }
    }

    fn log_stats(&self) {
        let udp_count = self.udp_packets_received.load(Ordering::Relaxed);
        let ws_count = self.websocket_messages_received.load(Ordering::Relaxed);
        let http_count = self.http_messages_received.load(Ordering::Relaxed);
        let total_count = self.total_messages_processed.load(Ordering::Relaxed);
        let bytes_count = self.total_bytes_processed.load(Ordering::Relaxed);

        // Calculate rate if we have previous report data
        use std::time::{SystemTime, UNIX_EPOCH};
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs();
        let last_time = self.last_report_time.swap(now, Ordering::Relaxed);
        let last_messages = self.last_report_messages.swap(total_count, Ordering::Relaxed);

        let time_diff = now.saturating_sub(last_time);
        let msg_diff = total_count.saturating_sub(last_messages);
        let rate = if time_diff > 0 { msg_diff / time_diff } else { 0 };

        log_stats!(info, "Performance stats: UDP: {}, WebSocket: {}, HTTP: {}, Total: {} ({} msg/s), Bytes: {}",
              udp_count, ws_count, http_count, total_count, rate, bytes_count);
    }
}

#[derive(Debug, Clone)]
enum ServerMessage {
    Http(String),
    WebSocket(String),
    Udp(Vec<u8>),
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct ServerConfig {
    pub version: String,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct HttpConfig {
    pub bind_ip: String,
    pub port: u16,
    pub request_timeout_ms: u64,
    pub shutdown_timeout_ms: u64,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct WebSocketConfig {
    pub ping_interval_ms: u64,
    pub connection_timeout_ms: u64,
    pub max_message_size: usize,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct UdpConfig {
    pub bind_ip: String,
    pub port: u16,
    pub buffer_size: usize,
    pub socket_timeout_ms: u64,
    pub multi_socket_enabled: bool,
    pub sockets_per_core: usize,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct ShutdownConfig {
    pub graceful_shutdown_timeout_ms: u64,
    pub force_shutdown_timeout_ms: u64,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
#[serde(rename_all = "lowercase")]
pub enum LogLevel {
    Trace,
    Debug,  
    Info,
    Warn,
    Error,
}

impl std::fmt::Display for LogLevel {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Trace => write!(f, "trace"),
            Self::Debug => write!(f, "debug"),
            Self::Info => write!(f, "info"),
            Self::Warn => write!(f, "warn"),
            Self::Error => write!(f, "error"),
        }
    }
}

impl From<LogLevel> for tracing::Level {
    fn from(level: LogLevel) -> Self {
        match level {
            LogLevel::Trace => Self::TRACE,
            LogLevel::Debug => Self::DEBUG,
            LogLevel::Info => Self::INFO,
            LogLevel::Warn => Self::WARN,
            LogLevel::Error => Self::ERROR,
        }
    }
}

impl From<LogLevel> for tracing_subscriber::filter::LevelFilter {
    fn from(level: LogLevel) -> Self {
        match level {
            LogLevel::Trace => Self::TRACE,
            LogLevel::Debug => Self::DEBUG,
            LogLevel::Info => Self::INFO,
            LogLevel::Warn => Self::WARN,
            LogLevel::Error => Self::ERROR,
        }
    }
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct ComponentLoggingConfig {
    #[serde(default = "default_true")]
    pub enabled: bool,
    #[serde(default = "default_info_level")]
    pub level: LogLevel,
    #[serde(default = "default_stdout_targets")]
    pub targets: Vec<String>,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct OutputConfig {
    #[serde(rename = "type")]
    pub output_type: String,
    #[serde(default)]
    pub format: Option<String>,
    #[serde(default)]
    pub path: Option<String>,
    #[serde(default)]
    pub color: Option<bool>,
    #[serde(default)]
    pub show_target: Option<bool>,
    #[serde(default)]
    pub show_thread_ids: Option<bool>,
    #[serde(default)]
    pub show_thread_names: Option<bool>,
    #[serde(default)]
    pub show_file: Option<bool>,
    #[serde(default)]
    pub show_line_number: Option<bool>,
    #[serde(default)]
    pub rotation: Option<String>,
    #[serde(default)]
    pub max_size: Option<String>,
    #[serde(default)]
    pub max_files: Option<u32>,
    // Syslog-specific fields
    #[serde(default)]
    pub facility: Option<String>,
    #[serde(default)]
    pub identity: Option<String>,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct FilterRule {
    pub component: String,
    pub level: LogLevel,
    pub pattern: String,
    pub action: String, // "allow" or "deny"
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct LoggingComponentsConfig {
    #[serde(default = "default_component_config")]
    pub http: ComponentLoggingConfig,
    #[serde(default = "default_component_config")]
    pub websocket: ComponentLoggingConfig,
    #[serde(default = "default_component_config")]
    pub udp: ComponentLoggingConfig,
    #[serde(default = "default_component_config")]
    pub processor: ComponentLoggingConfig,
    #[serde(default = "default_component_config")]
    pub stats: ComponentLoggingConfig,
    #[serde(default = "default_component_config")]
    pub config: ComponentLoggingConfig,
    #[serde(default = "default_component_config")]
    pub shutdown: ComponentLoggingConfig,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct TomlLoggingConfig {
    #[serde(default = "default_info_level")]
    pub level: LogLevel,
    #[serde(default = "default_format")]
    pub format: String,
    #[serde(default = "default_true")]
    pub async_logging: bool,
    #[serde(default = "default_buffer_size")]
    pub buffer_size: usize,
    #[serde(default = "default_timestamp_format")]
    pub timestamp_format: String,
    pub components: LoggingComponentsConfig,
    pub outputs: std::collections::HashMap<String, OutputConfig>,
    #[serde(default)]
    pub filters: Vec<FilterRule>,
}

#[derive(Debug, Deserialize, Serialize, Clone)]
pub struct AppConfig {
    pub server: ServerConfig,
    pub http: HttpConfig,
    pub websocket: WebSocketConfig,
    pub udp: UdpConfig,
    pub shutdown: ShutdownConfig,
    pub logging: TomlLoggingConfig,
}

// Default value functions
const fn default_true() -> bool { true }
const fn default_info_level() -> LogLevel { LogLevel::Info }
fn default_stdout_targets() -> Vec<String> { vec!["stdout".to_string()] }
fn default_format() -> String { "structured".to_string() }
const fn default_buffer_size() -> usize { 8192 }
fn default_timestamp_format() -> String { "rfc3339".to_string() }

fn default_component_config() -> ComponentLoggingConfig {
    ComponentLoggingConfig {
        enabled: true,
        level: LogLevel::Info,
        targets: vec!["stdout".to_string()],
    }
}

impl AppConfig {
    /// Load configuration from config.toml file
    /// 
    /// # Errors
    /// 
    /// Returns `ConfigError` if the configuration file cannot be read or parsed
    pub fn load() -> Result<Self, ConfigError> {
        let config = Config::builder()
            .add_source(config::File::with_name("config"))
            .build()?;
        
        config.try_deserialize()
    }
}

// Cross-platform shutdown signal handling
async fn shutdown_signal() {
    let ctrl_c = async {
        signal::ctrl_c()
            .await
            .expect("failed to install Ctrl+C handler");
    };

    #[cfg(unix)]
    let terminate = async {
        signal::unix::signal(signal::unix::SignalKind::terminate())
            .expect("failed to install signal handler")
            .recv()
            .await;
    };

    #[cfg(not(unix))]
    let terminate = std::future::pending::<()>();

    tokio::select! {
        () = ctrl_c => {
            log_shutdown!(info, "Received SIGINT (Ctrl+C), initiating shutdown");
        },
        () = terminate => {
            log_shutdown!(info, "Received SIGTERM, initiating shutdown");
        },
    }
}

// Background trace processor with shutdown coordination
// Uses batched writes for high performance under load
async fn start_trace_processor(
    trace_rx: flume::Receiver<trace::TraceEvent>,
    mut shutdown_rx: broadcast::Receiver<()>,
    _completion_tx: tokio::sync::mpsc::Sender<()>,
    trace_store: Arc<trace::TraceStore>,
) {
    info!("Trace processor started");

    const BATCH_SIZE: usize = 50;
    const BATCH_TIMEOUT_MS: u64 = 100;

    let mut batch: Vec<trace::TraceEvent> = Vec::with_capacity(BATCH_SIZE);
    let mut flush_needed = false;

    loop {
        tokio::select! {
            _ = shutdown_rx.recv() => {
                info!("Trace processor received shutdown signal");
                // Flush any remaining events before shutdown
                if !batch.is_empty() {
                    if let Err(e) = trace_store.store_events_batch(&batch) {
                        error!("Failed to store final trace batch: {}", e);
                    }
                }
                break;
            }
            event = trace_rx.recv_async() => {
                if let Ok(trace_event) = event {
                    batch.push(trace_event);

                    // Flush batch if it reaches target size
                    if batch.len() >= BATCH_SIZE {
                        flush_needed = true;
                    }
                } else {
                    info!("Trace channel closed");
                    // Flush any remaining events
                    if !batch.is_empty() {
                        if let Err(e) = trace_store.store_events_batch(&batch) {
                            error!("Failed to store final trace batch: {}", e);
                        }
                    }
                    break;
                }
            }
            _ = tokio::time::sleep(tokio::time::Duration::from_millis(BATCH_TIMEOUT_MS)), if !batch.is_empty() => {
                // Timeout: flush batch even if not full
                flush_needed = true;
            }
        }

        // Flush batch if needed
        if flush_needed {
            if let Err(e) = trace_store.store_events_batch(&batch) {
                error!("Failed to store trace batch: {}", e);
            }
            batch.clear();
            flush_needed = false;
        }
    }

    info!("Trace processor shutdown complete");
}

#[tokio::main]
#[allow(clippy::too_many_lines)] // Main orchestration function needs comprehensive setup
async fn main() {
    // Load configuration first (with basic error logging)
    let config = match AppConfig::load() {
        Ok(config) => config,
        Err(e) => {
            eprintln!("Failed to load configuration: {e}");
            std::process::exit(1);
        }
    };

    // Initialize advanced logging system from TOML configuration
    let logging_handle = match init_logging_from_config(&config.logging) {
        Ok(handle) => handle,
        Err(e) => {
            eprintln!("Failed to initialize logging: {e}");
            std::process::exit(1);
        }
    };

    log_config!(info, "Advanced logging system initialized from TOML configuration");
    log_config!(info, "Logging status:\n{}", logging_handle.status());
    log_config!(info, "Loaded configuration successfully");
    log_config!(debug, "Configuration: {:?}", config);
    
    // Log server start for ingestion testing  
    log_config!(info, "Desklog Server Started");

    // Create shutdown broadcast channel
    let (shutdown_tx, _) = broadcast::channel::<()>(1);
    
    // Create message processing channel using flume for high performance
    let (message_tx, message_rx) = flume::unbounded::<ServerMessage>();
    
    // Create performance metrics
    let metrics = PerformanceMetrics::new();

    // Create trace store and channel
    let trace_store = match trace::TraceStore::new("traces.db") {
        Ok(store) => {
            info!("Trace store initialized successfully");
            Some(Arc::new(store))
        }
        Err(e) => {
            warn!("Failed to initialize trace store: {}. Trace correlation disabled.", e);
            None
        }
    };

    let (trace_tx, trace_rx) = if trace_store.is_some() {
        let (tx, rx) = flume::unbounded::<trace::TraceEvent>();
        (Some(tx), Some(rx))
    } else {
        (None, None)
    };

    // Create task completion tracking channel (keep using tokio mpsc for shutdown coordination)
    let (completion_tx, mut completion_rx) = tokio::sync::mpsc::channel::<()>(1);

    // Start the trace processor if enabled
    let mut trace_handle = if let (Some(rx), Some(store)) = (trace_rx, trace_store.clone()) {
        let trace_shutdown_rx = shutdown_tx.subscribe();
        let trace_completion = completion_tx.clone();
        Some(tokio::spawn(start_trace_processor(
            rx,
            trace_shutdown_rx,
            trace_completion,
            store,
        )))
    } else {
        None
    };

    // Start the background message processor
    let processor_shutdown_rx = shutdown_tx.subscribe();
    let processor_completion = completion_tx.clone();
    let processor_metrics = metrics.clone();
    let mut processor_handle = tokio::spawn(start_message_processor(
        message_rx,
        processor_shutdown_rx,
        processor_completion,
        processor_metrics,
        trace_tx.clone(),
    ));

    // Start simple performance monitoring task
    let stats_shutdown_rx = shutdown_tx.subscribe();
    let stats_completion = completion_tx.clone();
    let stats_metrics = metrics.clone();
    let mut stats_handle = tokio::spawn(start_stats_logger(
        stats_shutdown_rx,
        stats_completion,
        stats_metrics,
    ));

    // Start the HTTP/WebSocket server
    let http_config = config.http.clone();
    let websocket_config = config.websocket.clone();
    let server_config = config.server.clone();
    let http_shutdown_rx = shutdown_tx.subscribe();
    let http_completion = completion_tx.clone();
    let ws_tx = message_tx.clone();
    let mut http_handle = tokio::spawn(start_http_server(
        ws_tx,
        http_config,
        websocket_config,
        server_config,
        http_shutdown_rx,
        http_completion,
        trace_store.clone(),
    ));

    // Start the UDP server(s)
    let udp_config = config.udp.clone();
    let mut udp_handles = Vec::new();
    
    if udp_config.multi_socket_enabled {
        let num_sockets = num_cpus::get() * udp_config.sockets_per_core;
        info!("Starting {} UDP sockets with SO_REUSEPORT", num_sockets);
        
        for i in 0..num_sockets {
            let udp_shutdown_rx = shutdown_tx.subscribe();
            let udp_completion = completion_tx.clone();
            let udp_tx = message_tx.clone();
            let udp_config_clone = udp_config.clone();
            
            let handle = tokio::spawn(start_udp_server_reuseport(
                udp_tx,
                udp_config_clone,
                udp_shutdown_rx,
                udp_completion,
                i,
            ));
            udp_handles.push(handle);
        }
    } else {
        let udp_shutdown_rx = shutdown_tx.subscribe();
        let udp_completion = completion_tx.clone();
        let udp_tx = message_tx.clone();
        let handle = tokio::spawn(start_udp_server_single(
            udp_tx,
            udp_config,
            udp_shutdown_rx,
            udp_completion,
        ));
        udp_handles.push(handle);
    }

    info!("Starting servers...");
    log_http!(info, "HTTP server: http://{}:{}", config.http.bind_ip, config.http.port);
    log_websocket!(info, "WebSocket server endpoint: ws://{}:{}/ws", config.http.bind_ip, config.http.port);
    log_udp!(info, "UDP server: {}:{}", config.udp.bind_ip, config.udp.port);

    // Drop the original completion sender so the receiver will close when all tasks complete
    drop(completion_tx);
    
    // Wait for shutdown signal or task completion
    tokio::select! {
        () = shutdown_signal() => {
            info!("Shutdown signal received, beginning graceful shutdown");
            
            // Signal all tasks to shutdown
            if let Err(e) = shutdown_tx.send(()) {
                warn!("Failed to send shutdown signal: {}", e);
            }
            
            // Wait for all tasks to complete with timeout
            let shutdown_timeout = Duration::from_millis(config.shutdown.graceful_shutdown_timeout_ms);
            let graceful_result = timeout(shutdown_timeout, async {
                // Wait for all completion senders to be dropped
                completion_rx.recv().await;
                while completion_rx.recv().await.is_some() {}
            }).await;
            
            if graceful_result == Ok(()) {
                info!("All tasks completed gracefully");
            } else {
                warn!("Graceful shutdown timeout exceeded, aborting remaining tasks");
                
                // Abort tasks that haven't completed
                http_handle.abort();
                for handle in &udp_handles {
                    handle.abort();
                }
                processor_handle.abort();
                stats_handle.abort();
                
                // Give a brief moment for abort to take effect
                let force_timeout = Duration::from_millis(config.shutdown.force_shutdown_timeout_ms);
                let _ = timeout(force_timeout, async {
                    let _ = tokio::try_join!(
                        http_handle,
                        processor_handle,
                        stats_handle,
                        future::try_join_all(udp_handles)
                    );
                }).await;
                
                info!("Force shutdown completed");
            }
        }
        result = &mut http_handle => {
            match result {
                Ok(()) => info!("HTTP server task completed"),
                Err(e) => error!("HTTP server task failed: {}", e),
            }
        }
        _ = future::select_all(udp_handles.iter_mut()) => {
            info!("A UDP server task completed");
        }
        result = &mut processor_handle => {
            match result {
                Ok(()) => info!("Message processor task completed"),
                Err(e) => error!("Message processor task failed: {}", e),
            }
        }
        result = &mut stats_handle => {
            match result {
                Ok(()) => info!("Stats logger task completed"),
                Err(e) => error!("Stats logger task failed: {}", e),
            }
        }
    }
    
    info!("Server shutdown complete");
}

// Background message processor with shutdown coordination
#[allow(clippy::cognitive_complexity)]
async fn start_message_processor(
    message_rx: flume::Receiver<ServerMessage>,
    mut shutdown_rx: broadcast::Receiver<()>,
    _completion_tx: tokio::sync::mpsc::Sender<()>, // Dropped when task completes for coordination
    metrics: PerformanceMetrics,
    trace_tx: Option<flume::Sender<trace::TraceEvent>>,
) {
    log_processor!(info, "Message processor started");

    loop {
        tokio::select! {
            // Handle shutdown signal
            _ = shutdown_rx.recv() => {
                log_processor!(info, "Message processor received shutdown signal");
                break;
            }
            // Handle incoming messages
            message = message_rx.recv_async() => {
                if let Ok(msg) = message {
                    process_message(&msg, &metrics, &trace_tx);
                } else {
                    info!("Message channel closed");
                    break;
                }
            }
        }
    }

    log_processor!(info, "Message processor shutdown complete");
}

fn process_message(message: &ServerMessage, metrics: &PerformanceMetrics, trace_tx: &Option<flume::Sender<trace::TraceEvent>>) {
    // Process message and update metrics
    match message {
        ServerMessage::Http(data) => {
            let preview = if data.len() > 200 { &data[..200] } else { data };
            log_processor!(info, "Processing HTTP message: {}", preview);
            log_processor!(debug, "Full HTTP message: {}", data);
            metrics.http_messages_received.fetch_add(1, Ordering::Relaxed);
            metrics.total_messages_processed.fetch_add(1, Ordering::Relaxed);
            metrics.total_bytes_processed.fetch_add(data.len() as u64, Ordering::Relaxed);
        }
        ServerMessage::WebSocket(data) => {
            let preview = if data.len() > 200 { &data[..200] } else { data };
            log_processor!(info, "Processing WebSocket message: {}", preview);
            log_processor!(debug, "Full WebSocket message: {}", data);
            metrics.websocket_messages_received.fetch_add(1, Ordering::Relaxed);
            metrics.total_messages_processed.fetch_add(1, Ordering::Relaxed);
            metrics.total_bytes_processed.fetch_add(data.len() as u64, Ordering::Relaxed);
        }
        ServerMessage::Udp(data) => {
            let data_str = String::from_utf8_lossy(data);
            let preview = if data_str.len() > 200 { &data_str[..200] } else { data_str.as_ref() };
            log_processor!(info, "Processing UDP message: {}", preview);
            log_processor!(debug, "Full UDP message: {} bytes", data.len());
            metrics.udp_packets_received.fetch_add(1, Ordering::Relaxed);
            metrics.total_messages_processed.fetch_add(1, Ordering::Relaxed);
            metrics.total_bytes_processed.fetch_add(data.len() as u64, Ordering::Relaxed);
        }
    }

    // Extract message string for trace parsing
    let message_str: std::borrow::Cow<str> = match message {
        ServerMessage::Http(data) | ServerMessage::WebSocket(data) => std::borrow::Cow::Borrowed(data.as_str()),
        ServerMessage::Udp(data) => String::from_utf8_lossy(data),
    };

    // Try to parse as trace event (if message is JSON)
    if let Some(tx) = trace_tx {
        match serde_json::from_str::<trace::TraceEvent>(&message_str) {
            Ok(trace_event) => {
                log_processor!(debug, "Parsed trace event: {} / {}", trace_event.trace_id, trace_event.event);
                if let Err(e) = tx.send(trace_event) {
                    log_processor!(error, "Failed to send trace event to processor: {}", e);
                }
            }
            Err(e) => {
                // Only log at debug level since many messages aren't trace events
                log_processor!(debug, "Message is not a trace event: {}", e);
            }
        }
    }
}

#[allow(clippy::cognitive_complexity)] // Complex server function needs to handle many scenarios
async fn start_stats_logger(
    mut shutdown_rx: broadcast::Receiver<()>,
    _completion_tx: tokio::sync::mpsc::Sender<()>,
    metrics: PerformanceMetrics,
) {
    info!("Performance stats logger started");
    let mut stats_interval = tokio::time::interval(Duration::from_secs(30));
    
    loop {
        tokio::select! {
            _ = shutdown_rx.recv() => {
                info!("Stats logger received shutdown signal");
                break;
            }
            _ = stats_interval.tick() => {
                metrics.log_stats();
            }
        }
    }
    
    info!("Stats logger shutdown complete");
}

// Trace API handlers
async fn get_trace_handler(
    Path(trace_id): Path<String>,
    trace_store: Arc<trace::TraceStore>,
) -> impl IntoResponse {
    match trace_store.get_trace(&trace_id) {
        Ok(events) => Json(json!({
            "trace_id": trace_id,
            "events": events,
            "count": events.len()
        })),
        Err(e) => Json(json!({
            "error": format!("Failed to get trace: {}", e)
        })),
    }
}

async fn get_timeline_handler(
    Path(trace_id): Path<String>,
    trace_store: Arc<trace::TraceStore>,
) -> impl IntoResponse {
    match trace_store.get_trace_timeline(&trace_id) {
        Ok(timeline) => Json(json!(timeline)),
        Err(e) => Json(json!({
            "error": format!("Failed to get timeline: {}", e)
        })),
    }
}

#[derive(Deserialize)]
struct ListTracesQuery {
    start_ms: Option<i64>,
    end_ms: Option<i64>,
    source: Option<String>,
}

async fn list_traces_handler(
    Query(params): Query<ListTracesQuery>,
    trace_store: Arc<trace::TraceStore>,
) -> impl IntoResponse {
    let now_ms = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_millis() as i64;

    let start_ms = params.start_ms.unwrap_or(now_ms - 3600000); // Default: last hour
    let end_ms = params.end_ms.unwrap_or(now_ms);

    match trace_store.get_traces_in_range(start_ms, end_ms, params.source.as_deref()) {
        Ok(trace_ids) => Json(json!({
            "trace_ids": trace_ids,
            "count": trace_ids.len(),
            "start_ms": start_ms,
            "end_ms": end_ms
        })),
        Err(e) => Json(json!({
            "error": format!("Failed to list traces: {}", e)
        })),
    }
}

#[allow(clippy::cognitive_complexity)]
async fn start_http_server(
    ws_tx: flume::Sender<ServerMessage>,
    http_config: HttpConfig,
    websocket_config: WebSocketConfig,
    server_config: ServerConfig,
    mut shutdown_rx: broadcast::Receiver<()>,
    _completion_tx: tokio::sync::mpsc::Sender<()>, // Dropped when task completes for coordination
    trace_store: Option<Arc<trace::TraceStore>>,
) {
    log_http!(info, "HTTP server starting on {}:{}", http_config.bind_ip, http_config.port);

    let http_tx = ws_tx.clone();

    // Build router with optional trace API endpoints
    let mut app = Router::new()
        .route("/status", get(move |query| status_handler(query, server_config.clone(), Some(http_tx.clone()))))
        .route("/ws", get(move |upgrade| websocket_handler(upgrade, ws_tx, websocket_config)));

    // Add trace API routes if trace store is available
    if let Some(store) = trace_store {
        let store1 = store.clone();
        let store2 = store.clone();
        let store3 = store.clone();

        app = app
            .route("/api/trace/:trace_id", get(move |path| get_trace_handler(path, store1.clone())))
            .route("/api/trace/:trace_id/timeline", get(move |path| get_timeline_handler(path, store2.clone())))
            .route("/api/traces", get(move |query| list_traces_handler(query, store3.clone())));
    }

    let app = app.layer(CorsLayer::permissive());

    let bind_addr = format!("{}:{}", http_config.bind_ip, http_config.port);
    let listener = match TcpListener::bind(&bind_addr).await {
        Ok(listener) => listener,
        Err(e) => {
            if e.kind() == std::io::ErrorKind::AddrInUse {
                error!("HTTP server port {} is already in use. Please check if another server is running or change the port in config.toml", http_config.port);
            } else {
                error!("Failed to bind HTTP server to {}: {}", bind_addr, e);
            }
            std::process::exit(1);
        }
    };
    
    let shutdown_future = async move {
        let _ = shutdown_rx.recv().await;
        info!("HTTP server received shutdown signal");
    };
    
    info!("HTTP server listening on {}", bind_addr);
    
    let result = axum::serve(listener, app)
        .with_graceful_shutdown(shutdown_future)
        .await;
        
    match result {
        Ok(()) => info!("HTTP server shutdown gracefully"),
        Err(e) => error!("HTTP server error: {}", e),
    }
}

#[allow(clippy::unused_async)] // Required for Axum handler trait
async fn status_handler(
    Query(params): Query<std::collections::HashMap<String, String>>,
    server_config: ServerConfig,
    tx: Option<flume::Sender<ServerMessage>>,
) -> impl IntoResponse {
    // If there's a message in query params, send it through the channel
    if let Some(msg) = params.get("msg").or_else(|| params.get("message")) {
        if let Some(sender) = tx {
            let _ = sender.send_async(ServerMessage::Http(msg.clone())).await;
        }
    }

    Json(json!({
        "version": server_config.version,
        "status": "running"
    }))
}

#[allow(clippy::unused_async)] // Required for Axum handler trait
async fn websocket_handler(
    ws: WebSocketUpgrade,
    tx: flume::Sender<ServerMessage>,
    websocket_config: WebSocketConfig,
) -> impl IntoResponse {
    ws.on_upgrade(move |socket| handle_websocket(socket, tx, websocket_config))
}

#[allow(clippy::cognitive_complexity)]
async fn handle_websocket(mut socket: WebSocket, tx: flume::Sender<ServerMessage>, websocket_config: WebSocketConfig) {
    log_websocket!(debug, "New WebSocket connection established");
    let connection_timeout = Duration::from_millis(websocket_config.connection_timeout_ms);
    
    loop {
        let receive_result = timeout(connection_timeout, socket.recv()).await;
        
        match receive_result {
            Ok(Some(msg)) => {
                match msg {
                    Ok(axum::extract::ws::Message::Text(text)) => {
                        if text.len() > websocket_config.max_message_size {
                            log_websocket!(warn, "WebSocket message too large: {} bytes", text.len());
                            break;
                        }
                        if let Err(e) = tx.send(ServerMessage::WebSocket(text)) {
                            log_websocket!(warn, "Failed to send WebSocket message to channel: {}", e);
                            break;
                        }
                    }
                    Ok(axum::extract::ws::Message::Binary(data)) => {
                        if data.len() > websocket_config.max_message_size {
                            warn!("WebSocket binary message too large: {} bytes", data.len());
                            break;
                        }
                        let text = String::from_utf8_lossy(&data).to_string();
                        if let Err(e) = tx.send(ServerMessage::WebSocket(text)) {
                            warn!("Failed to send WebSocket binary message to channel: {}", e);
                            break;
                        }
                    }
                    Ok(axum::extract::ws::Message::Close(_)) => {
                        debug!("WebSocket connection closed by client");
                        break;
                    }
                    Err(e) => {
                        warn!("WebSocket error: {}", e);
                        break;
                    }
                    _ => {}
                }
            }
            Ok(None) => {
                debug!("WebSocket connection closed by client");
                break;
            }
            Err(_) => {
                debug!("WebSocket connection timed out");
                break;
            }
        }
    }
    
    debug!("WebSocket connection terminated");
}


#[allow(clippy::cognitive_complexity)] // Complex UDP server with SO_REUSEPORT handling
async fn start_udp_server_reuseport(
    tx: flume::Sender<ServerMessage>,
    udp_config: UdpConfig,
    mut shutdown_rx: broadcast::Receiver<()>,
    _completion_tx: tokio::sync::mpsc::Sender<()>,
    socket_id: usize,
) {
    log_udp!(info, "UDP server socket {} starting on {}:{}", socket_id, udp_config.bind_ip, udp_config.port);
    
    let bind_addr = format!("{}:{}", udp_config.bind_ip, udp_config.port);
    
    // Create SO_REUSEPORT socket
    let std_socket = match create_reuseport_udp_socket(&bind_addr) {
        Ok(socket) => socket,
        Err(e) => {
            if e.to_string().contains("Address already in use") {
                error!("UDP server port {} is already in use. Please check if another server is running or change the port in config.toml", udp_config.port);
            } else {
                error!("Failed to create SO_REUSEPORT UDP socket {}: {}", socket_id, e);
            }
            std::process::exit(1);
        }
    };
    
    // Convert to tokio socket
    std_socket.set_nonblocking(true).expect("Failed to set socket nonblocking");
    let socket = match UdpSocket::from_std(std_socket) {
        Ok(socket) => socket,
        Err(e) => {
            error!("Failed to convert std socket to tokio socket {}: {}", socket_id, e);
            std::process::exit(1);
        }
    };

    let mut buf = vec![0; udp_config.buffer_size];
    let socket_timeout = Duration::from_millis(udp_config.socket_timeout_ms);
    
    info!("UDP server socket {} listening on {}", socket_id, bind_addr);

    loop {
        tokio::select! {
            _ = shutdown_rx.recv() => {
                info!("UDP server socket {} received shutdown signal", socket_id);
                break;
            }
            receive_result = timeout(socket_timeout, socket.recv_from(&mut buf)) => {
                match receive_result {
                    Ok(Ok((len, addr))) => {
                        debug!("Socket {} received UDP packet from {}: {} bytes", socket_id, addr, len);
                        let data = buf[..len].to_vec();
                        if let Err(e) = tx.send(ServerMessage::Udp(data)) {
                            warn!("Socket {} failed to send UDP message to channel: {}", socket_id, e);
                            break;
                        }
                    }
                    Ok(Err(e)) => {
                        error!("UDP server socket {} error: {}", socket_id, e);
                        break;
                    }
                    Err(_) => {
                        // Timeout occurred, continue listening
                    }
                }
            }
        }
    }
    
    info!("UDP server socket {} shutdown complete", socket_id);
}

#[allow(clippy::cognitive_complexity)] // Complex UDP server with comprehensive error handling
async fn start_udp_server_single(
    tx: flume::Sender<ServerMessage>,
    udp_config: UdpConfig,
    mut shutdown_rx: broadcast::Receiver<()>,
    _completion_tx: tokio::sync::mpsc::Sender<()>,
) {
    log_udp!(info, "UDP server starting on {}:{}", udp_config.bind_ip, udp_config.port);
    
    let bind_addr = format!("{}:{}", udp_config.bind_ip, udp_config.port);
    let socket = match UdpSocket::bind(&bind_addr).await {
        Ok(socket) => socket,
        Err(e) => {
            if e.kind() == std::io::ErrorKind::AddrInUse {
                error!("UDP server port {} is already in use. Please check if another server is running or change the port in config.toml", udp_config.port);
            } else {
                error!("Failed to bind UDP server to {}: {}", bind_addr, e);
            }
            std::process::exit(1);
        }
    };

    let mut buf = vec![0; udp_config.buffer_size];
    let socket_timeout = Duration::from_millis(udp_config.socket_timeout_ms);
    
    info!("UDP server listening on {}", bind_addr);

    loop {
        tokio::select! {
            _ = shutdown_rx.recv() => {
                info!("UDP server received shutdown signal");
                break;
            }
            receive_result = timeout(socket_timeout, socket.recv_from(&mut buf)) => {
                match receive_result {
                    Ok(Ok((len, addr))) => {
                        debug!("Received UDP packet from {}: {} bytes", addr, len);
                        let data = buf[..len].to_vec();
                        if let Err(e) = tx.send(ServerMessage::Udp(data)) {
                            warn!("Failed to send UDP message to channel: {}", e);
                            break;
                        }
                    }
                    Ok(Err(e)) => {
                        error!("UDP server error: {}", e);
                        break;
                    }
                    Err(_) => {
                        // Timeout occurred, continue listening
                    }
                }
            }
        }
    }
    
    info!("UDP server shutdown complete");
}