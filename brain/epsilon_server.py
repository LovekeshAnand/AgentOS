"""
brain/epsilon_server.py
=======================
The persistent FastAPI model completion + vision server. Runs on localhost:8085.
Wraps TieredModelManager for text generation and VisionClient for image processing.
"""

import sys
import os
import yaml
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional, List
from contextlib import asynccontextmanager

# Add parent directory so we can import from brain
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from brain.model_manager import TieredModelManager
from brain.vision import VisionClient

CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config.yaml")

def load_config() -> dict:
    with open(CONFIG_PATH, "r") as f:
        return yaml.safe_load(f)

config = load_config()
model_manager = TieredModelManager(config)
vision_client = VisionClient(config)

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("[EpsilonServer] Starting model manager...")
    await model_manager.startup()
    yield
    print("[EpsilonServer] Shutting down model manager...")
    await model_manager.shutdown()

app = FastAPI(title="Epsilon Brain Server", version="2.0.0", lifespan=lifespan)

class GenerateRequest(BaseModel):
    prompt: str
    tier: str = "fast"
    max_tokens: int = 256
    temperature: float = 0.1
    repeat_penalty: float = 1.1
    stop: Optional[List[str]] = None

class VisionAnalyzeRequest(BaseModel):
    image_path: str
    instruction: str

class VisionFindCoordsRequest(BaseModel):
    image_path: str
    element_description: str

@app.get("/status")
async def get_status():
    return {
        "status": "Epsilon Brain Server Active",
        "model_manager": model_manager.status(),
        "vision_model": vision_client.primary_model,
    }

@app.post("/generate")
async def generate_completion(req: GenerateRequest):
    try:
        response = await model_manager.generate(
            prompt=req.prompt,
            tier=req.tier,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
            repeat_penalty=req.repeat_penalty,
            stop=req.stop
        )
        return {"ok": True, "result": response}
    except Exception as e:
        print(f"[EpsilonServer Error] /generate failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/vision/analyze")
async def analyze_vision(req: VisionAnalyzeRequest):
    try:
        result = await vision_client.analyze_screenshot(req.image_path, req.instruction)
        return {"ok": True, "result": result}
    except Exception as e:
        print(f"[EpsilonServer Error] /vision/analyze failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/vision/coords")
async def find_coordinates(req: VisionFindCoordsRequest):
    try:
        result = await vision_client.find_element_coordinates(req.image_path, req.element_description)
        return {"ok": True, "result": result}
    except Exception as e:
        print(f"[EpsilonServer Error] /vision/coords failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8085)
