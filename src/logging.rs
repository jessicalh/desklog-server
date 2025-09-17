use parking_lot::RwLock;
use std::fmt::Write;
use std::sync::Arc;
use tracing::{Level, Metadata};
use tracing_subscriber::{
    filter::{FilterFn, LevelFilter}, 
    fmt,
    layer::SubscriberExt,
    reload,
    util::SubscriberInitExt,
    Registry,
};
use tracing_appender::rolling::Rotation;
use syslog_tracing::{Syslog, Facility, Options};
use std::ffi::CString;

// Component bitmasks for fine-grained logging control
pub const HTTP_COMPONENT: u32 = 1 << 0;      // 0001 - HTTP server operations
pub const WEBSOCKET_COMPONENT: u32 = 1 << 1; // 0010 - WebSocket operations
pub const UDP_COMPONENT: u32 = 1 << 2;       // 0100 - UDP server operations
pub const PROCESSOR_COMPONENT: u32 = 1 << 3; // 1000 - Message processing
pub const STATS_COMPONENT: u32 = 1 << 4;     // 10000 - Performance statistics
pub const CONFIG_COMPONENT: u32 = 1 << 5;    // 100000 - Configuration loading
pub const SHUTDOWN_COMPONENT: u32 = 1 << 6;  // 1000000 - Shutdown coordination

// Default enabled components (all except debug-heavy ones)
pub const DEFAULT_COMPONENTS: u32 = HTTP_COMPONENT 
    | WEBSOCKET_COMPONENT 
    | UDP_COMPONENT 
    | PROCESSOR_COMPONENT 
    | STATS_COMPONENT 
    | CONFIG_COMPONENT 
    | SHUTDOWN_COMPONENT;


/// Advanced logging configuration with runtime control
#[derive(Debug, Clone)]
pub struct LoggingConfig {
    /// Bitmask of enabled components
    pub enabled_components: Arc<RwLock<u32>>,
    /// Global log level filter
    pub level_filter: Arc<RwLock<LevelFilter>>,
    /// Component-specific level overrides
    pub component_levels: Arc<RwLock<std::collections::HashMap<u32, Level>>>,
}

impl Default for LoggingConfig {
    fn default() -> Self {
        Self {
            enabled_components: Arc::new(RwLock::new(DEFAULT_COMPONENTS)),
            level_filter: Arc::new(RwLock::new(LevelFilter::INFO)),
            component_levels: Arc::new(RwLock::new(std::collections::HashMap::new())),
        }
    }
}

impl LoggingConfig {
    /// Create a new logging configuration
    pub fn new() -> Self {
        Self::default()
    }

    /// Enable specific components
    #[allow(dead_code)] // Public API for future use
    pub fn enable_components(&self, components: u32) {
        let mut enabled = self.enabled_components.write();
        *enabled |= components;
    }

    /// Disable specific components
    #[allow(dead_code)] // Public API for future use
    pub fn disable_components(&self, components: u32) {
        let mut enabled = self.enabled_components.write();
        *enabled &= !components;
    }

    /// Set the global log level
    pub fn set_level(&self, level: LevelFilter) {
        *self.level_filter.write() = level;
    }

    /// Set component-specific log level
    pub fn set_component_level(&self, component: u32, level: Level) {
        self.component_levels.write().insert(component, level);
    }

    /// Check if a component should log at a given level
    pub fn should_log(&self, component: u32, level: Level) -> bool {
        let enabled = *self.enabled_components.read();
        if (enabled & component) == 0 {
            return false;
        }

        // Check component-specific level first
        if let Some(&component_level) = self.component_levels.read().get(&component) {
            return level <= component_level;
        }

        // Fall back to global level
        let global_level = *self.level_filter.read();
        level <= global_level.into_level().unwrap_or(Level::ERROR)
    }

    /// Get current status as a formatted string
    pub fn status(&self) -> String {
        let enabled = *self.enabled_components.read();
        let global_level = *self.level_filter.read();
        let component_levels = self.component_levels.read();

        let mut status = format!("Global Level: {global_level:?}\n");
        status.push_str("Enabled Components:\n");
        
        if enabled & HTTP_COMPONENT != 0 { status.push_str("  - HTTP\n"); }
        if enabled & WEBSOCKET_COMPONENT != 0 { status.push_str("  - WebSocket\n"); }
        if enabled & UDP_COMPONENT != 0 { status.push_str("  - UDP\n"); }
        if enabled & PROCESSOR_COMPONENT != 0 { status.push_str("  - Message Processor\n"); }
        if enabled & STATS_COMPONENT != 0 { status.push_str("  - Statistics\n"); }
        if enabled & CONFIG_COMPONENT != 0 { status.push_str("  - Configuration\n"); }
        if enabled & SHUTDOWN_COMPONENT != 0 { status.push_str("  - Shutdown\n"); }

        if !component_levels.is_empty() {
            status.push_str("Component-specific levels:\n");
            for (&component, &level) in component_levels.iter() {
                let name = match component {
                    HTTP_COMPONENT => "HTTP",
                    WEBSOCKET_COMPONENT => "WebSocket",
                    UDP_COMPONENT => "UDP",
                    PROCESSOR_COMPONENT => "Message Processor",
                    STATS_COMPONENT => "Statistics",
                    CONFIG_COMPONENT => "Configuration",
                    SHUTDOWN_COMPONENT => "Shutdown",
                    _ => "Unknown",
                };
                writeln!(status, "  - {name}: {level:?}").unwrap();
            }
        }

        status
    }
}

/// Extract component from target string
fn extract_component_from_target(target: &str) -> u32 {
    if target.contains("http") { HTTP_COMPONENT }
    else if target.contains("websocket") || target.contains("ws") { WEBSOCKET_COMPONENT }
    else if target.contains("udp") { UDP_COMPONENT }
    else if target.contains("processor") || target.contains("message") { PROCESSOR_COMPONENT }
    else if target.contains("stats") || target.contains("performance") { STATS_COMPONENT }
    else if target.contains("config") { CONFIG_COMPONENT }
    else if target.contains("shutdown") || target.contains("signal") { SHUTDOWN_COMPONENT }
    else { 0 } // Unknown component, allow by default
}


/// Initialize the logging system from TOML configuration
pub fn init_logging_from_config(toml_config: &crate::TomlLoggingConfig) -> Result<LoggingHandle, Box<dyn std::error::Error>> {
    // Convert TOML config to internal LoggingConfig
    let internal_config = LoggingConfig::new();
    
    // Set global level
    internal_config.set_level(toml_config.level.clone().into());
    
    // Configure components based on TOML
    let mut enabled_mask = 0u32;
    
    if toml_config.components.http.enabled {
        enabled_mask |= HTTP_COMPONENT;
        internal_config.set_component_level(HTTP_COMPONENT, toml_config.components.http.level.clone().into());
    }
    
    if toml_config.components.websocket.enabled {
        enabled_mask |= WEBSOCKET_COMPONENT;
        internal_config.set_component_level(WEBSOCKET_COMPONENT, toml_config.components.websocket.level.clone().into());
    }
    
    if toml_config.components.udp.enabled {
        enabled_mask |= UDP_COMPONENT;
        internal_config.set_component_level(UDP_COMPONENT, toml_config.components.udp.level.clone().into());
    }
    
    if toml_config.components.processor.enabled {
        enabled_mask |= PROCESSOR_COMPONENT;
        internal_config.set_component_level(PROCESSOR_COMPONENT, toml_config.components.processor.level.clone().into());
    }
    
    if toml_config.components.stats.enabled {
        enabled_mask |= STATS_COMPONENT;
        internal_config.set_component_level(STATS_COMPONENT, toml_config.components.stats.level.clone().into());
    }
    
    if toml_config.components.config.enabled {
        enabled_mask |= CONFIG_COMPONENT;
        internal_config.set_component_level(CONFIG_COMPONENT, toml_config.components.config.level.clone().into());
    }
    
    if toml_config.components.shutdown.enabled {
        enabled_mask |= SHUTDOWN_COMPONENT;
        internal_config.set_component_level(SHUTDOWN_COMPONENT, toml_config.components.shutdown.level.clone().into());
    }
    
    *internal_config.enabled_components.write() = enabled_mask;
    
    // For now, just use existing init_logging - multi-destination can be added later
    // TODO: Enable init_logging_with_outputs when syslog/file outputs are configured
    eprintln!("ℹ Multi-destination logging is configured but not yet implemented");
    for (name, output_config) in &toml_config.outputs {
        match output_config.output_type.as_str() {
            "syslog" => eprintln!("   - Syslog output '{}' configured (facility: {:?})", name, output_config.facility),
            "file" => eprintln!("   - File output '{}' configured (path: {:?})", name, output_config.path),
            _ => {}
        }
    }
    
    init_logging(Arc::new(internal_config))
}

/// Helper function to parse syslog facility from string
#[allow(dead_code)]
fn parse_syslog_facility(facility_str: &str) -> Facility {
    match facility_str.to_lowercase().as_str() {
        "user" => Facility::User,
        "daemon" => Facility::Daemon,
        "local0" => Facility::Local0,
        "local1" => Facility::Local1,
        "local2" => Facility::Local2,
        "local3" => Facility::Local3,
        "local4" => Facility::Local4,
        "local5" => Facility::Local5,
        "local6" => Facility::Local6,
        "local7" => Facility::Local7,
        _ => Facility::Daemon, // Default fallback
    }
}

/// Helper function to parse file rotation from string
#[allow(dead_code)]
fn parse_file_rotation(rotation_str: &str) -> Rotation {
    match rotation_str.to_lowercase().as_str() {
        "minutely" => Rotation::MINUTELY,
        "hourly" => Rotation::HOURLY,
        "daily" => Rotation::DAILY,
        "never" => Rotation::NEVER,
        _ => Rotation::DAILY, // Default fallback
    }
}

/// Initialize the logging system with advanced filtering and multiple outputs
/// TODO: This function needs to be completed to handle complex tracing layer types
#[allow(dead_code)]
#[allow(clippy::unnecessary_wraps)] // Keep Result for future extensibility
pub fn init_logging_with_outputs(
    config: Arc<LoggingConfig>,
    _outputs: &std::collections::HashMap<String, crate::OutputConfig>
) -> Result<LoggingHandle, Box<dyn std::error::Error>> {
    // For now, just fall back to basic init_logging
    // TODO: Implement multi-destination logging when tracing layer type issues are resolved
    init_logging(config)
}

/// Create a syslog layer from output configuration
#[allow(dead_code)]
fn create_syslog_layer(config: &crate::OutputConfig) -> Result<Syslog, Box<dyn std::error::Error>> {
    let facility = parse_syslog_facility(config.facility.as_deref().unwrap_or("daemon"));
    let identity = config.identity.as_deref().unwrap_or("desklog-server");
    
    let identity_cstring = CString::new(identity)
        .map_err(|e| format!("Invalid syslog identity: {e}"))?;
    
    let syslog = Syslog::new(identity_cstring, Options::default(), facility)
        .ok_or("Failed to create syslog connection")?;
    
    Ok(syslog)
}

/// Create a file layer from output configuration  
#[allow(dead_code)]
fn create_file_layer(config: &crate::OutputConfig) -> Result<Box<dyn tracing_subscriber::Layer<Registry> + Send + Sync>, Box<dyn std::error::Error>> {
    let path = config.path.as_deref().unwrap_or("/var/log/desklog-server.log");
    let rotation = parse_file_rotation(config.rotation.as_deref().unwrap_or("daily"));
    let max_files = config.max_files.unwrap_or(7) as usize;
    
    // Extract directory and filename from path
    let path_buf = std::path::Path::new(path);
    let directory = path_buf.parent().unwrap_or(std::path::Path::new("/var/log"));
    let filename = path_buf.file_stem().unwrap_or(std::ffi::OsStr::new("desklog-server")).to_string_lossy();
    
    let file_appender = tracing_appender::rolling::Builder::new()
        .rotation(rotation)
        .filename_prefix(filename.as_ref())
        .max_log_files(max_files)
        .build(directory)?;
    
    let file_layer = fmt::Layer::default()
        .with_writer(file_appender)
        .with_target(true)
        .with_thread_ids(false) // Less clutter in log files
        .with_thread_names(false)
        .with_file(false)
        .with_line_number(false)
        .with_ansi(false) // No colors in files
        .compact();
    
    Ok(Box::new(file_layer))
}

/// Initialize the logging system with advanced filtering
#[allow(clippy::unnecessary_wraps)] // Keep Result for future extensibility
pub fn init_logging(config: Arc<LoggingConfig>) -> Result<LoggingHandle, Box<dyn std::error::Error>> {
    let config_clone = Arc::clone(&config);
    
    // Create a custom filter function
    let custom_filter = FilterFn::new(move |metadata: &Metadata| {
        let component = extract_component_from_target(metadata.target());
        let level = *metadata.level();
        
        // If no component detected, use global level
        if component == 0 {
            let global_level = *config_clone.level_filter.read();
            return level <= global_level.into_level().unwrap_or(Level::ERROR);
        }
        
        config_clone.should_log(component, level)
    });

    // Create the subscriber with reload capability
    let (filter_layer, reload_handle) = reload::Layer::new(custom_filter);
    
    let subscriber = Registry::default()
        .with(filter_layer)
        .with(
            fmt::Layer::default()
                .with_target(true)
                .with_thread_ids(true)
                .with_thread_names(true)
                .with_file(true)
                .with_line_number(true)
                .compact()
        );

    subscriber.init();

    Ok(LoggingHandle {
        config,
        _reload_handle: Box::new(reload_handle),
    })
}

/// Handle for runtime logging control  
pub struct LoggingHandle {
    config: Arc<LoggingConfig>,
    _reload_handle: Box<dyn std::any::Any + Send + Sync>,
}

impl LoggingHandle {
    /// Get the current logging configuration
    #[allow(dead_code)] // Public API for future use
    pub fn config(&self) -> Arc<LoggingConfig> {
        Arc::clone(&self.config)
    }

    /// Update component enable/disable mask
    #[allow(dead_code)] // Public API for future use
    pub fn update_components(&self, enabled_mask: u32) {
        *self.config.enabled_components.write() = enabled_mask;
        // Note: The filter will pick up changes automatically since it reads from the Arc<RwLock>
    }

    /// Update global log level
    #[allow(dead_code)] // Public API for future use
    pub fn update_level(&self, level: LevelFilter) {
        *self.config.level_filter.write() = level;
    }

    /// Enable debug logging for specific components
    #[allow(dead_code)] // Public API for future use
    pub fn enable_debug_for_components(&self, components: u32) {
        let mut component_levels = self.config.component_levels.write();
        if components & HTTP_COMPONENT != 0 { component_levels.insert(HTTP_COMPONENT, Level::DEBUG); }
        if components & WEBSOCKET_COMPONENT != 0 { component_levels.insert(WEBSOCKET_COMPONENT, Level::DEBUG); }
        if components & UDP_COMPONENT != 0 { component_levels.insert(UDP_COMPONENT, Level::DEBUG); }
        if components & PROCESSOR_COMPONENT != 0 { component_levels.insert(PROCESSOR_COMPONENT, Level::DEBUG); }
        if components & STATS_COMPONENT != 0 { component_levels.insert(STATS_COMPONENT, Level::DEBUG); }
        if components & CONFIG_COMPONENT != 0 { component_levels.insert(CONFIG_COMPONENT, Level::DEBUG); }
        if components & SHUTDOWN_COMPONENT != 0 { component_levels.insert(SHUTDOWN_COMPONENT, Level::DEBUG); }
    }

    /// Get current logging status
    pub fn status(&self) -> String {
        self.config.status()
    }
}

/// Convenience macros for component-specific logging
#[macro_export]
macro_rules! log_http {
    ($level:ident, $($arg:tt)*) => {
        tracing::$level!(target: "desklog::http", $($arg)*);
    };
}

#[macro_export]
macro_rules! log_websocket {
    ($level:ident, $($arg:tt)*) => {
        tracing::$level!(target: "desklog::websocket", $($arg)*);
    };
}

#[macro_export]
macro_rules! log_udp {
    ($level:ident, $($arg:tt)*) => {
        tracing::$level!(target: "desklog::udp", $($arg)*);
    };
}

#[macro_export]
macro_rules! log_processor {
    ($level:ident, $($arg:tt)*) => {
        tracing::$level!(target: "desklog::processor", $($arg)*);
    };
}

#[macro_export]
macro_rules! log_stats {
    ($level:ident, $($arg:tt)*) => {
        tracing::$level!(target: "desklog::stats", $($arg)*);
    };
}

#[macro_export]
macro_rules! log_config {
    ($level:ident, $($arg:tt)*) => {
        tracing::$level!(target: "desklog::config", $($arg)*);
    };
}

#[macro_export]
macro_rules! log_shutdown {
    ($level:ident, $($arg:tt)*) => {
        tracing::$level!(target: "desklog::shutdown", $($arg)*);
    };
}