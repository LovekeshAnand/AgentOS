"""
memory/embed.py
===============
Local CPU-bound embedding generator using sentence-transformers.
"""

from sentence_transformers import SentenceTransformer
import numpy as np

# Cache model instance
_model = None

def get_model():
    global _model
    if _model is None:
        print("[Embed] Loading local sentence-transformers model (all-MiniLM-L6-v2)...")
        # Load from HF local cache or download on CPU
        _model = SentenceTransformer("all-MiniLM-L6-v2", device="cpu")
    return _model

def generate_embedding(text: str) -> list:
    """Generate 384-dimensional embedding for context retrieval."""
    model = get_model()
    embedding = model.encode(text)
    # Ensure float32 list
    return [float(x) for x in embedding]
