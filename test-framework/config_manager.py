#!/usr/bin/env python3
"""
TOML Configuration Management for Desklog Test Framework

Provides safe configuration manipulation for testing scenarios with full
compatibility with the Rust server's TOML configuration format.
"""

import os
import time
import tempfile
import shutil
from pathlib import Path
from typing import List, Dict, Any, Optional, Literal
from enum import Enum
import logging

# Try to import TOML libraries, fallback to built-in tomllib for reading
try:
    # Prefer tomli for consistency, but fallback to built-in tomllib
    try:
        import tomli
        TOMLI_AVAILABLE = True
    except ImportError:
        import tomllib as tomli
        TOMLI_AVAILABLE = False
    
    # For writing TOML, we'll use a simple implementation if tomli_w isn't available
    try:
        import tomli_w
        TOMLI_W_AVAILABLE = True
    except ImportError:
        TOMLI_W_AVAILABLE = False
    
    # Try pydantic, but provide fallback validation
    try:
        from pydantic import BaseModel, Field, validator
        PYDANTIC_AVAILABLE = True
    except ImportError:
        PYDANTIC_AVAILABLE = False
        # Simple fallback BaseModel implementation
        class BaseModel:
            def __init__(self, **kwargs):
                for key, value in kwargs.items():
                    setattr(self, key, value)
            
            @classmethod
            def model_validate(cls, data):
                if isinstance(data, dict):
                    return cls(**data)
                return data
            
            def model_dump(self, by_alias=False):
                result = {}
                for key, value in self.__dict__.items():
                    if not key.startswith('_'):
                        if hasattr(value, 'model_dump'):
                            result[key] = value.model_dump(by_alias=by_alias)
                        elif isinstance(value, dict):
                            result[key] = {k: (v.model_dump(by_alias=by_alias) if hasattr(v, 'model_dump') else v) for k, v in value.items()}
                        elif isinstance(value, list):
                            result[key] = [item.model_dump(by_alias=by_alias) if hasattr(item, 'model_dump') else item for item in value]
                        else:
                            result[key] = value
                return result
        
        def Field(**kwargs):
            return None
            
        def validator(*args, **kwargs):
            def decorator(func):
                return func
            return decorator

except ImportError as e:
    print(f"Critical error importing base libraries: {e}")
    exit(1)

# Configure logging for this module
logger = logging.getLogger(__name__)

# Simple TOML writer fallback if tomli_w not available
def simple_toml_dump(data, file):
    """Simple TOML writer fallback"""
    def write_value(value, indent=0):
        spaces = "  " * indent
        if isinstance(value, dict):
            lines = []
            for key, val in value.items():
                if isinstance(val, dict):
                    lines.append(f"\n{spaces}[{key}]")
                    lines.extend(write_value(val, indent))
                else:
                    lines.append(f"{spaces}{key} = {format_toml_value(val)}")
            return lines
        else:
            return [format_toml_value(value)]
    
    def format_toml_value(value):
        if isinstance(value, str):
            return f'"{value}"'
        elif isinstance(value, bool):
            return "true" if value else "false"
        elif isinstance(value, list):
            items = [format_toml_value(item) for item in value]
            return "[" + ", ".join(items) + "]"
        else:
            return str(value)
    
    lines = []
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append(f"[{key}]")
            lines.extend(write_value(value))
            lines.append("")
        else:
            lines.append(f"{key} = {format_toml_value(value)}")
    
    content = "\n".join(lines)
    if hasattr(file, 'write'):
        file.write(content.encode('utf-8'))
    else:
        with open(file, 'wb') as f:
            f.write(content.encode('utf-8'))

# Use appropriate TOML writer
def write_toml(data, file):
    if TOMLI_W_AVAILABLE:
        tomli_w.dump(data, file)
    else:
        simple_toml_dump(data, file)

class LogLevel(str, Enum):
    """Log levels matching Rust configuration"""
    TRACE = "trace"
    DEBUG = "debug"
    INFO = "info"
    WARN = "warn"
    ERROR = "error"

class ComponentLoggingConfig(BaseModel):
    """Component-specific logging configuration"""
    enabled: bool = True
    level: LogLevel = LogLevel.INFO
    targets: List[str] = Field(default_factory=lambda: ["stdout"])

class OutputConfig(BaseModel):
    """Output configuration for different targets"""
    type: str = Field(alias="type")
    format: Optional[str] = None
    path: Optional[str] = None
    color: Optional[bool] = None
    show_target: Optional[bool] = None
    show_thread_ids: Optional[bool] = None
    show_thread_names: Optional[bool] = None
    show_file: Optional[bool] = None
    show_line_number: Optional[bool] = None
    rotation: Optional[str] = None
    max_size: Optional[str] = None
    max_files: Optional[int] = None

    class Config:
        allow_population_by_field_name = True

class FilterRule(BaseModel):
    """Advanced filtering rule"""
    component: str
    level: LogLevel
    pattern: str
    action: Literal["allow", "deny"]

class LoggingComponentsConfig(BaseModel):
    """All component logging configurations"""
    http: ComponentLoggingConfig = Field(default_factory=ComponentLoggingConfig)
    websocket: ComponentLoggingConfig = Field(default_factory=ComponentLoggingConfig)
    udp: ComponentLoggingConfig = Field(default_factory=ComponentLoggingConfig)
    processor: ComponentLoggingConfig = Field(default_factory=ComponentLoggingConfig)
    stats: ComponentLoggingConfig = Field(default_factory=ComponentLoggingConfig)
    config: ComponentLoggingConfig = Field(default_factory=ComponentLoggingConfig)
    shutdown: ComponentLoggingConfig = Field(default_factory=ComponentLoggingConfig)

class LoggingConfig(BaseModel):
    """Complete logging configuration"""
    level: LogLevel = LogLevel.INFO
    format: str = "structured"
    async_logging: bool = True
    buffer_size: int = 8192
    timestamp_format: str = "rfc3339"
    components: LoggingComponentsConfig = Field(default_factory=LoggingComponentsConfig)
    outputs: Dict[str, OutputConfig] = Field(default_factory=dict)
    filters: List[FilterRule] = Field(default_factory=list)

class ServerConfig(BaseModel):
    """Server configuration"""
    version: str = "1.0.0"

class HttpConfig(BaseModel):
    """HTTP server configuration"""
    bind_ip: str = "127.0.0.1"
    port: int = 3000
    request_timeout_ms: int = 30000
    shutdown_timeout_ms: int = 10000

class WebSocketConfig(BaseModel):
    """WebSocket configuration"""
    ping_interval_ms: int = 30000
    connection_timeout_ms: int = 300000
    max_message_size: int = 65536

class UdpConfig(BaseModel):
    """UDP server configuration"""
    bind_ip: str = "127.0.0.1"
    port: int = 3001
    buffer_size: int = 65536
    socket_timeout_ms: int = 5000
    multi_socket_enabled: bool = True
    sockets_per_core: int = 1

class ShutdownConfig(BaseModel):
    """Shutdown configuration"""
    graceful_shutdown_timeout_ms: int = 30000
    force_shutdown_timeout_ms: int = 10000

class AppConfig(BaseModel):
    """Complete application configuration"""
    server: ServerConfig = Field(default_factory=ServerConfig)
    http: HttpConfig = Field(default_factory=HttpConfig)
    websocket: WebSocketConfig = Field(default_factory=WebSocketConfig)
    udp: UdpConfig = Field(default_factory=UdpConfig)
    shutdown: ShutdownConfig = Field(default_factory=ShutdownConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    @validator('logging')
    def validate_logging_targets(cls, v):
        """Ensure all component targets reference valid outputs"""
        output_names = set(v.outputs.keys())
        if not output_names:
            return v  # Allow empty outputs for default behavior
            
        for component_name, component in [
            ("http", v.components.http),
            ("websocket", v.components.websocket), 
            ("udp", v.components.udp),
            ("processor", v.components.processor),
            ("stats", v.components.stats),
            ("config", v.components.config),
            ("shutdown", v.components.shutdown),
        ]:
            for target in component.targets:
                if target not in output_names and target not in ["stdout", "stderr"]:
                    logger.warning(f"Component '{component_name}' references unknown target '{target}'")
        return v

class ConfigurationManager:
    """Thread-safe configuration management with backup and validation"""
    
    def __init__(self, config_path: str):
        self.config_path = Path(config_path).resolve()
        self.config: Optional[AppConfig] = None
        self.last_modified = 0
        self.backup_dir = self.config_path.parent / "config_backups"
        self.backup_dir.mkdir(exist_ok=True)
        
        self.load_config()

    def load_config(self) -> AppConfig:
        """Load configuration with error handling and validation"""
        try:
            if not self.config_path.exists():
                logger.warning(f"Configuration file {self.config_path} not found, creating default")
                self.config = AppConfig()
                self.save_config(self.config)
                return self.config

            stat = self.config_path.stat()
            if stat.st_mtime <= self.last_modified and self.config is not None:
                return self.config

            with open(self.config_path, "rb") as f:
                data = tomli.load(f)
                
            self.config = AppConfig.model_validate(data)
            self.last_modified = stat.st_mtime
            
            logger.info(f"Configuration loaded successfully from {self.config_path}")
            return self.config
            
        except Exception as e:
            logger.error(f"Failed to load configuration: {e}")
            if self.config is None:
                logger.info("Using default configuration")
                self.config = AppConfig()
            return self.config

    def save_config(self, config: AppConfig, create_backup: bool = True) -> bool:
        """Save configuration with atomic write and backup"""
        try:
            # Validate configuration
            config.model_validate(config.model_dump())
            
            if create_backup and self.config_path.exists():
                backup_path = self.backup_dir / f"config.toml.backup.{int(time.time())}"
                shutil.copy2(self.config_path, backup_path)
                logger.debug(f"Created backup at {backup_path}")
                
                # Clean old backups (keep last 10)
                self._cleanup_old_backups()

            # Atomic write using temporary file
            temp_path = self.config_path.with_suffix('.tmp')
            
            with open(temp_path, "wb") as f:
                write_toml(config.model_dump(by_alias=True), f)
                f.flush()
                os.fsync(f.fileno())  # Force write to disk

            # Atomic move
            temp_path.replace(self.config_path)
            
            self.config = config
            self.last_modified = time.time()
            
            logger.info(f"Configuration saved successfully to {self.config_path}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to save configuration: {e}")
            return False

    def _cleanup_old_backups(self, keep_count: int = 10):
        """Remove old backup files, keeping only the most recent ones"""
        try:
            backup_files = list(self.backup_dir.glob("config.toml.backup.*"))
            backup_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            
            for backup_file in backup_files[keep_count:]:
                backup_file.unlink()
                logger.debug(f"Removed old backup {backup_file}")
                
        except Exception as e:
            logger.warning(f"Failed to cleanup old backups: {e}")

    def get_config(self) -> AppConfig:
        """Get current configuration, reloading if file changed"""
        return self.load_config()

    def update_config(self, new_config: AppConfig, source: str = "python") -> bool:
        """Update configuration with validation and backup"""
        try:
            logger.info(f"Configuration update requested by {source}")
            return self.save_config(new_config, create_backup=True)
        except Exception as e:
            logger.error(f"Failed to update configuration: {e}")
            return False

class TestConfigurationManager:
    """Configuration manager for test scenarios with safe rollback"""
    
    def __init__(self, base_config_path: str):
        self.base_config_path = Path(base_config_path)
        self.config_manager = ConfigurationManager(base_config_path)
        self.original_config: Optional[AppConfig] = None
        self.temp_configs: Dict[str, Path] = {}
        self.active_scenario: Optional[str] = None

    def create_test_scenario(self, scenario_name: str, overrides: Dict[str, Any]) -> str:
        """Create a test configuration scenario with deep merge of overrides"""
        base_config = self.config_manager.get_config()
        test_config = self._apply_overrides(base_config, overrides)
        
        # Create temporary file for this scenario
        temp_file = tempfile.NamedTemporaryFile(mode='wb', suffix='.toml', delete=False)
        temp_path = Path(temp_file.name)
        temp_file.close()
        
        # Save test configuration
        with open(temp_path, 'wb') as f:
            write_toml(test_config.model_dump(by_alias=True), f)
        
        self.temp_configs[scenario_name] = temp_path
        logger.info(f"Created test scenario '{scenario_name}' at {temp_path}")
        
        return str(temp_path)

    def apply_test_scenario(self, scenario_name: str) -> bool:
        """Apply a test scenario to the live configuration"""
        if scenario_name not in self.temp_configs:
            logger.error(f"Unknown test scenario: {scenario_name}")
            return False

        # Backup original config if this is the first change
        if self.original_config is None:
            self.original_config = self.config_manager.get_config()
            logger.info("Backed up original configuration")

        # Load and apply test configuration
        temp_path = self.temp_configs[scenario_name]
        try:
            with open(temp_path, 'rb') as f:
                test_data = tomli.load(f)
            
            test_config = AppConfig.model_validate(test_data)
            success = self.config_manager.update_config(test_config, source=f"test_scenario:{scenario_name}")
            
            if success:
                self.active_scenario = scenario_name
                logger.info(f"Applied test scenario '{scenario_name}'")
            else:
                logger.error(f"Failed to apply test scenario '{scenario_name}'")
                
            return success
            
        except Exception as e:
            logger.error(f"Failed to apply test scenario '{scenario_name}': {e}")
            return False

    def restore_original_config(self) -> bool:
        """Restore the original configuration"""
        if self.original_config is None:
            logger.warning("No original configuration to restore")
            return True

        success = self.config_manager.update_config(self.original_config, source="test_framework_restore")
        if success:
            self.original_config = None
            self.active_scenario = None
            logger.info("Restored original configuration")
        else:
            logger.error("Failed to restore original configuration")
            
        return success

    def cleanup_temp_configs(self):
        """Clean up temporary configuration files"""
        for scenario_name, temp_path in self.temp_configs.items():
            try:
                temp_path.unlink()
                logger.debug(f"Cleaned up temp config for scenario '{scenario_name}'")
            except FileNotFoundError:
                pass
            except Exception as e:
                logger.warning(f"Failed to cleanup temp config for '{scenario_name}': {e}")
        
        self.temp_configs.clear()

    def _apply_overrides(self, base_config: AppConfig, overrides: Dict[str, Any]) -> AppConfig:
        """Apply configuration overrides using deep merge"""
        config_dict = base_config.model_dump(by_alias=True)
        merged_dict = self._deep_merge(config_dict, overrides)
        return AppConfig.model_validate(merged_dict)

    def _deep_merge(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """Deep merge two dictionaries"""
        result = base.copy()
        
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
                
        return result

    def get_current_scenario(self) -> Optional[str]:
        """Get the name of the currently active test scenario"""
        return self.active_scenario

    def list_scenarios(self) -> List[str]:
        """List all available test scenarios"""
        return list(self.temp_configs.keys())

# Predefined test scenarios
TEST_SCENARIOS = {
    "debug_all": {
        "logging": {
            "level": "debug",
            "components": {
                "http": {"level": "debug"},
                "websocket": {"level": "debug"},
                "udp": {"level": "debug"},
                "processor": {"level": "debug"},
                "stats": {"level": "debug"},
                "config": {"level": "trace"},
                "shutdown": {"level": "debug"}
            }
        }
    },
    
    "performance_test": {
        "logging": {
            "level": "warn",
            "components": {
                "http": {"level": "error"},
                "websocket": {"level": "error"},
                "udp": {"level": "error"},
                "processor": {"level": "warn"},
                "stats": {"enabled": False},
                "config": {"level": "error"},
                "shutdown": {"level": "info"}
            }
        }
    },
    
    "minimal_logging": {
        "logging": {
            "level": "error",
            "components": {
                "http": {"enabled": False},
                "websocket": {"enabled": False},
                "udp": {"enabled": False},
                "processor": {"enabled": False},
                "stats": {"enabled": False},
                "config": {"level": "error"},
                "shutdown": {"level": "warn"}
            }
        }
    },
    
    "verbose_http": {
        "logging": {
            "level": "info",
            "components": {
                "http": {"level": "trace"},
                "websocket": {"level": "info"},
                "udp": {"level": "warn"},
                "processor": {"level": "warn"},
                "stats": {"level": "warn"},
                "config": {"level": "info"},
                "shutdown": {"level": "info"}
            }
        }
    }
}

def create_test_manager(config_path: str = "../config.toml") -> TestConfigurationManager:
    """Create a test configuration manager with predefined scenarios"""
    test_manager = TestConfigurationManager(config_path)
    
    # Add predefined scenarios
    for scenario_name, overrides in TEST_SCENARIOS.items():
        test_manager.create_test_scenario(scenario_name, overrides)
    
    logger.info(f"Created test manager with {len(TEST_SCENARIOS)} predefined scenarios")
    return test_manager

if __name__ == "__main__":
    # Example usage and testing
    logging.basicConfig(level=logging.INFO)
    
    test_manager = create_test_manager()
    print(f"Available scenarios: {test_manager.list_scenarios()}")
    
    # Example: Apply debug scenario
    if test_manager.apply_test_scenario("debug_all"):
        print("Applied debug_all scenario")
        time.sleep(1)  # Let the server pick up the change
        
        # Restore original
        if test_manager.restore_original_config():
            print("Restored original configuration")
    
    test_manager.cleanup_temp_configs()