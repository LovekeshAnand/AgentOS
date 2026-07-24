"""
memory/db.py
============
SQLite database setup and migration scripts, with sqlite-vec vector capabilities.
"""

import sqlite3
import sqlite_vec
import os

DB_PATH = "d:/AgentOS/memory.db"

def get_connection():
    db = sqlite3.connect(DB_PATH)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    return db

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db = get_connection()
    cursor = db.cursor()

    # 1. Episodic Memory
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS episodes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        raw_text TEXT NOT NULL,
        category TEXT,
        outcome TEXT
    );
    """)

    # 2. Vector Table for Episodic Memory (384-dimensional embeddings)
    try:
        cursor.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS vec_episodes USING vec0(
            rowid INTEGER PRIMARY KEY,
            embedding float[384]
        );
        """)
    except sqlite3.OperationalError as e:
        print(f"[MemoryDB] Warning: Could not create vec_episodes virtual table (sqlite-vec extension issue): {e}")

    # 3. Behavioral Memory
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS patterns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trigger_condition TEXT NOT NULL,
        action_sequence TEXT NOT NULL,          -- JSON list of apps/tasks
        confidence REAL DEFAULT 0.1,
        last_seen TEXT,
        times_observed INTEGER DEFAULT 1
    );
    """)

    # 4. Preference Memory
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS preferences (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT UNIQUE,
        value TEXT NOT NULL,
        source TEXT,                            -- "explicit" or "inferred"
        confidence REAL DEFAULT 1.0
    );
    """)

    # 5. Workflow Memory
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS workflows (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        intent_label TEXT NOT NULL,
        task_graph_json TEXT NOT NULL,
        success_rate REAL DEFAULT 1.0,
        last_used TEXT
    );
    """)

    db.commit()
    db.close()
    print("[MemoryDB] Database initialized successfully.")

if __name__ == "__main__":
    init_db()
