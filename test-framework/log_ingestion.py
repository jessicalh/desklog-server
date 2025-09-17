#!/usr/bin/env python3
"""
Log Ingestion System for Desklog Test Framework

Provides SQLite-based log storage and search functionality.
"""

import sqlite3
import threading
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional, Tuple
import queue
import time

logger = logging.getLogger(__name__)

class LogIngestionManager:
    """Manages log ingestion into SQLite database"""
    
    def __init__(self, db_path: str = "test_framework_logs.db"):
        self.db_path = Path(db_path)
        self.db_lock = threading.Lock()
        self.ingestion_thread = None
        self.is_ingesting = False
        self.process_manager = None  # Will be set by the caller
        self.seen_log_hashes = set()  # Track processed logs to prevent duplicates
        self.max_seen_hashes = 10000  # Limit memory usage
        
        self._init_database()
    
    def _init_database(self):
        """Initialize SQLite database with log table"""
        with sqlite3.connect(self.db_path) as conn:
            # Create table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS server_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    datetime TEXT NOT NULL,
                    log_content TEXT NOT NULL,
                    log_level TEXT,
                    stream TEXT,
                    raw_timestamp TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Create indexes separately
            conn.execute("CREATE INDEX IF NOT EXISTS idx_datetime ON server_logs(datetime)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_log_level ON server_logs(log_level)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON server_logs(created_at)")
            
            conn.commit()
        logger.info(f"Initialized log database at {self.db_path}")
    
    def _parse_log_datetime(self, log_entry: Dict) -> str:
        """Parse datetime from log entry for proper sorting"""
        try:
            # Try to parse the timestamp from the log entry
            if 'timestamp' in log_entry:
                dt = datetime.fromisoformat(log_entry['timestamp'].replace('Z', '+00:00'))
                return dt.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]  # Millisecond precision
            else:
                return datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
        except Exception as e:
            logger.warning(f"Failed to parse datetime from log entry: {e}")
            return datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]
    
    def _extract_log_level_from_content(self, content: str) -> str:
        """Extract log level from log content using regex"""
        # Look for structured log level patterns in the actual log format
        # The format appears to be: timestamp [LEVEL] ... or ... \x1b[32m INFO\x1b[0m ...
        
        # First try to match ANSI colored log levels (most specific)
        ansi_pattern = r'\x1b\[\d+m\s*(TRACE|DEBUG|INFO|WARN|WARNING|ERROR|ERR)\s*\x1b\[0m'
        match = re.search(ansi_pattern, content, re.IGNORECASE)
        if match:
            level = match.group(1).lower()
            if level in ['err', 'error']:
                return 'error'
            elif level in ['warn', 'warning']:
                return 'warn'
            else:
                return level
        
        # Fallback to bracket format: [LEVEL]
        bracket_pattern = r'\[(TRACE|DEBUG|INFO|WARN|WARNING|ERROR|ERR)\]'
        match = re.search(bracket_pattern, content, re.IGNORECASE)
        if match:
            level = match.group(1).lower()
            if level in ['err', 'error']:
                return 'error'
            elif level in ['warn', 'warning']:
                return 'warn'
            else:
                return level
        
        # Last resort: look for standalone level words (less specific)
        level_patterns = [
            r'\b(ERROR|ERR)\b',
            r'\b(WARN|WARNING)\b', 
            r'\b(INFO)\b',
            r'\b(DEBUG)\b',
            r'\b(TRACE)\b'
        ]
        
        content_upper = content.upper()
        for pattern in level_patterns:
            if re.search(pattern, content_upper):
                match = re.search(pattern, content_upper)
                level = match.group(1).lower()
                if level in ['err', 'error']:
                    return 'error'
                elif level in ['warn', 'warning']:
                    return 'warn'
                else:
                    return level
        
        return 'info'  # Default level
    
    def _create_log_hash(self, log_entry: Dict) -> str:
        """Create a hash for log entry to detect duplicates"""
        import hashlib
        key = f"{log_entry.get('timestamp', '')}{log_entry.get('message', '')}{log_entry.get('stream', '')}"
        return hashlib.md5(key.encode()).hexdigest()
    
    def _ingestion_worker(self):
        """Background thread worker for log ingestion"""
        batch_size = 50
        batch_timeout = 2.0  # seconds
        batch = []
        last_batch_time = time.time()
        
        logger.debug("Log ingestion worker started")
        
        while self.is_ingesting:
            try:
                if not self.process_manager:
                    logger.debug("No process manager, waiting...")
                    time.sleep(1)
                    continue
                
                # Monitor the ProcessManager's log queue
                processed_any = False
                temp_logs = []
                
                # Get logs from ProcessManager queue - duplicate them for ingestion
                with self.process_manager.log_lock:
                    # Create a temporary list to store queue contents
                    temp_queue_contents = []
                    
                    # Extract all items from queue
                    while not self.process_manager.log_queue.empty():
                        try:
                            log_entry = self.process_manager.log_queue.get_nowait()
                            temp_queue_contents.append(log_entry)
                            temp_logs.append(log_entry)  # Copy for ingestion
                        except queue.Empty:
                            break
                    
                    # Put all items back into the queue for the API endpoint
                    for log_entry in temp_queue_contents:
                        try:
                            self.process_manager.log_queue.put_nowait(log_entry)
                        except queue.Full:
                            # If queue is full, we've filled it back up, break
                            break
                
                # Process new logs for ingestion
                for log_entry in temp_logs:
                    log_hash = self._create_log_hash(log_entry)
                    if log_hash not in self.seen_log_hashes:
                        self.seen_log_hashes.add(log_hash)
                        
                        # Limit memory usage of seen hashes
                        if len(self.seen_log_hashes) > self.max_seen_hashes:
                            # Remove oldest half
                            hashes_list = list(self.seen_log_hashes)
                            self.seen_log_hashes = set(hashes_list[len(hashes_list)//2:])
                        
                        # Prepare for database insertion
                        parsed_datetime = self._parse_log_datetime(log_entry)
                        log_level = log_entry.get('level', self._extract_log_level_from_content(log_entry.get('message', '')))
                        
                        ingestion_data = (
                            parsed_datetime,
                            log_entry.get('message', ''),
                            log_level,
                            log_entry.get('stream', 'stdout'),
                            log_entry.get('timestamp', '')
                        )
                        batch.append(ingestion_data)
                        processed_any = True
                
                # Process batch if it's full or timeout reached
                current_time = time.time()
                if (len(batch) >= batch_size or 
                    (batch and current_time - last_batch_time >= batch_timeout)):
                    
                    if batch:
                        self._insert_log_batch(batch)
                        batch.clear()
                        last_batch_time = current_time
                
                # Small delay if no logs were processed
                if not processed_any:
                    time.sleep(0.5)
                
            except Exception as e:
                logger.error(f"Error in ingestion worker: {e}")
                time.sleep(1)
        
        # Process remaining batch before shutting down
        if batch:
            self._insert_log_batch(batch)
    
    def _insert_log_batch(self, batch: List[Dict]):
        """Insert a batch of log entries into database"""
        try:
            with self.db_lock:
                with sqlite3.connect(self.db_path) as conn:
                    conn.executemany("""
                        INSERT INTO server_logs 
                        (datetime, log_content, log_level, stream, raw_timestamp)
                        VALUES (?, ?, ?, ?, ?)
                    """, batch)
                    conn.commit()
            
            logger.debug(f"Inserted batch of {len(batch)} log entries")
        except Exception as e:
            logger.error(f"Failed to insert log batch: {e}")
    
    def start_ingestion(self, process_manager=None):
        """Start the log ingestion background thread"""
        if self.is_ingesting:
            return
        
        self.process_manager = process_manager
        self.is_ingesting = True
        self.ingestion_thread = threading.Thread(
            target=self._ingestion_worker,
            daemon=True
        )
        self.ingestion_thread.start()
        logger.info("Started log ingestion thread")
    
    def stop_ingestion(self):
        """Stop the log ingestion background thread"""
        if not self.is_ingesting:
            return
        
        self.is_ingesting = False
        if self.ingestion_thread and self.ingestion_thread.is_alive():
            self.ingestion_thread.join(timeout=5.0)
        logger.info("Stopped log ingestion thread")
    
    
    def search_logs(
        self, 
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        search_text: Optional[str] = None,
        log_levels: Optional[List[str]] = None,
        limit: int = 100,
        offset: int = 0
    ) -> Tuple[List[Dict], int]:
        """
        Search logs with various filters
        
        Returns: (results, total_count)
        """
        conditions = []
        params = []
        
        if start_datetime:
            conditions.append("datetime >= ?")
            params.append(start_datetime)
            
        if end_datetime:
            conditions.append("datetime <= ?")
            params.append(end_datetime)
            
        if search_text:
            conditions.append("log_content LIKE ?")
            params.append(f"%{search_text}%")
            
        if log_levels:
            placeholders = ','.join(['?' for _ in log_levels])
            conditions.append(f"log_level IN ({placeholders})")
            params.extend(log_levels)
        
        where_clause = " AND ".join(conditions) if conditions else "1=1"
        
        # Get total count
        count_query = f"""
            SELECT COUNT(*) FROM server_logs 
            WHERE {where_clause}
        """
        
        # Get results
        data_query = f"""
            SELECT datetime, log_content, log_level, stream, raw_timestamp, created_at
            FROM server_logs 
            WHERE {where_clause}
            ORDER BY datetime DESC, id DESC
            LIMIT ? OFFSET ?
        """
        
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                
                # Get count
                cursor = conn.execute(count_query, params)
                total_count = cursor.fetchone()[0]
                
                # Get data
                cursor = conn.execute(data_query, params + [limit, offset])
                results = []
                for row in cursor.fetchall():
                    results.append({
                        'datetime': row['datetime'],
                        'log_content': row['log_content'],
                        'log_level': row['log_level'],
                        'stream': row['stream'],
                        'raw_timestamp': row['raw_timestamp'],
                        'created_at': row['created_at']
                    })
                
                return results, total_count
                
        except Exception as e:
            logger.error(f"Failed to search logs: {e}")
            return [], 0
    
    def get_recent_logs(self, limit: int = 100) -> List[Dict]:
        """Get the most recent log entries"""
        results, _ = self.search_logs(limit=limit)
        return results
    
    def clear_logs(self, older_than_days: Optional[int] = None):
        """Clear logs, optionally only those older than specified days"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                if older_than_days:
                    cutoff_date = (datetime.now() - timedelta(days=older_than_days)).strftime('%Y-%m-%d %H:%M:%S')
                    cursor = conn.execute("DELETE FROM server_logs WHERE datetime < ?", (cutoff_date,))
                else:
                    cursor = conn.execute("DELETE FROM server_logs")
                
                deleted_count = cursor.rowcount
                conn.commit()
                
            logger.info(f"Cleared {deleted_count} log entries")
            return deleted_count
        except Exception as e:
            logger.error(f"Failed to clear logs: {e}")
            return 0
    
    def get_log_stats(self) -> Dict:
        """Get statistics about stored logs"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute("""
                    SELECT 
                        COUNT(*) as total_logs,
                        MIN(datetime) as earliest_log,
                        MAX(datetime) as latest_log,
                        COUNT(DISTINCT log_level) as unique_levels
                    FROM server_logs
                """)
                row = cursor.fetchone()
                
                # Get level breakdown
                cursor = conn.execute("""
                    SELECT log_level, COUNT(*) as count
                    FROM server_logs
                    GROUP BY log_level
                """)
                level_counts = dict(cursor.fetchall())
                
                return {
                    'total_logs': row[0],
                    'earliest_log': row[1],
                    'latest_log': row[2],
                    'unique_levels': row[3],
                    'level_counts': level_counts
                }
        except Exception as e:
            logger.error(f"Failed to get log stats: {e}")
            return {}

# Global instance
log_ingestion_manager = None

def get_log_ingestion_manager() -> LogIngestionManager:
    """Get the global log ingestion manager instance"""
    global log_ingestion_manager
    if log_ingestion_manager is None:
        log_ingestion_manager = LogIngestionManager()
        # Don't auto-start here - let the caller start with proper process_manager
    return log_ingestion_manager