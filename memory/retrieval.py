"""
memory/retrieval.py
===================
Coordinates memory operations (Episodic, Preferences, and Behavioral Patterns).
"""

import datetime
import json
import sqlite_vec
from memory.db import get_connection
from memory.embed import generate_embedding

def add_episode(raw_text: str, category: str = None, outcome: str = "success"):
    """Log episode to memory. Runs embedding in background thread to avoid blocking."""
    import threading

    def _run():
        try:
            timestamp = datetime.datetime.now().isoformat()
            embedding = generate_embedding(raw_text)
            db = get_connection()
            cursor = db.cursor()
            cursor.execute(
                "INSERT INTO episodes (timestamp, raw_text, category, outcome) VALUES (?, ?, ?, ?)",
                (timestamp, raw_text, category, outcome)
            )
            row_id = cursor.lastrowid
            serialized_vector = sqlite_vec.serialize_float32(embedding)
            cursor.execute(
                "INSERT INTO vec_episodes (rowid, embedding) VALUES (?, ?)",
                (row_id, serialized_vector)
            )
            db.commit()
        except Exception as e:
            pass  # Memory errors should never break task execution

    threading.Thread(target=_run, daemon=True).start()


def search_episodes(query_text: str, k: int = 3) -> list:
    query_vector = generate_embedding(query_text)
    serialized_vector = sqlite_vec.serialize_float32(query_vector)

    db = get_connection()
    cursor = db.cursor()
    results = []

    try:
        # Match using vec_episodes
        cursor.execute(
            """
            SELECT rowid, distance 
            FROM vec_episodes 
            WHERE embedding MATCH ? AND k = ?
            ORDER BY distance ASC
            """,
            (serialized_vector, k)
        )
        matches = cursor.fetchall()

        for rowid, distance in matches:
            cursor.execute("SELECT timestamp, raw_text, category, outcome FROM episodes WHERE id = ?", (rowid,))
            episode = cursor.fetchone()
            if episode:
                results.append({
                    "id": rowid,
                    "timestamp": episode[0],
                    "text": episode[1],
                    "category": episode[2],
                    "outcome": episode[3],
                    "distance": distance
                })
    except Exception as e:
        print(f"[Memory] Search failed: {e}")
    finally:
        db.close()

    return results

def get_preferences() -> dict:
    db = get_connection()
    cursor = db.cursor()
    prefs = {}
    try:
        cursor.execute("SELECT key, value FROM preferences")
        for key, value in cursor.fetchall():
            prefs[key] = value
    except Exception as e:
        print(f"[Memory] Fetching preferences failed: {e}")
    finally:
        db.close()
    return prefs

def set_preference(key: str, value: str, source: str = "explicit", confidence: float = 1.0):
    db = get_connection()
    cursor = db.cursor()
    try:
        cursor.execute(
            """
            INSERT OR REPLACE INTO preferences (key, value, source, confidence)
            VALUES (?, ?, ?, ?)
            """,
            (key, value, source, confidence)
        )
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"[Memory] Setting preference failed: {e}")
    finally:
        db.close()

def log_app_launch(app_name: str, context_trigger: str):
    """Logs app launch and checks for repeating sequences (pattern mining)."""
    db = get_connection()
    cursor = db.cursor()
    now_iso = datetime.datetime.now().isoformat()
    try:
        # Simple lookup: did we see this exact trigger recently?
        cursor.execute(
            "SELECT id, times_observed, confidence FROM patterns WHERE trigger_condition = ?",
            (context_trigger,)
        )
        pattern = cursor.fetchone()
        if pattern:
            pat_id, times, conf = pattern
            times += 1
            # Adjust confidence upward with observation count
            new_conf = min(1.0, conf + 0.15)
            cursor.execute(
                """
                UPDATE patterns 
                SET times_observed = ?, confidence = ?, last_seen = ? 
                WHERE id = ?
                """,
                (times, new_conf, now_iso, pat_id)
            )
        else:
            # Create a simple new pattern record
            cursor.execute(
                """
                INSERT INTO patterns (trigger_condition, action_sequence, confidence, last_seen)
                VALUES (?, ?, ?, ?)
                """,
                (context_trigger, json.dumps([app_name]), 0.2, now_iso)
            )
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"[Memory] Logging launch pattern failed: {e}")
    finally:
        db.close()

def get_proactive_patterns(context_trigger: str) -> list:
    db = get_connection()
    cursor = db.cursor()
    matching_actions = []
    try:
        cursor.execute(
            "SELECT action_sequence, confidence FROM patterns WHERE trigger_condition = ? AND confidence > 0.5",
            (context_trigger,)
        )
        for seq_json, conf in cursor.fetchall():
            matching_actions.append({
                "sequence": json.loads(seq_json),
                "confidence": conf
            })
    except Exception as e:
        print(f"[Memory] Fetching pattern suggestions failed: {e}")
    finally:
        db.close()
    return matching_actions
