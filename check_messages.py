#!/usr/bin/env python3
import sqlite3
import re

conn = sqlite3.connect('test-framework/test_framework_logs.db')
cursor = conn.cursor()
cursor.execute("""
SELECT log_content
FROM server_logs
WHERE log_content LIKE '%Processing%MESSAGE%'
ORDER BY id DESC
LIMIT 20
""")

found = []
for row in cursor.fetchall():
    if 'MESSAGE' in row[0]:
        # Extract just the message part
        match = re.search(r'Processing \w+ message: (.+?)(?:\x1b|\[|$)', row[0])
        if match:
            msg = match.group(1).strip()
            found.append(msg)
            print(f'Found: {msg}')

print(f"\nTotal messages found: {len(found)}")
conn.close()