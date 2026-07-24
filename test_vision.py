import asyncio
import os
from brain.vision import VisionClient

async def test_vision():
    print("=== TESTING OPENROUTER VISION PIPELINE ===")
    config = {
        "openrouter": {
            "api_key": os.environ.get("OPENROUTER_API_KEY", "credential_key:openrouter_api_key"),
            "vision_model": "google/gemma-4-27b-it:free",
        }
    }
    client = VisionClient(config)

    # Create a simple test image using PIL
    test_img_path = "d:/AgentOS/tmp/test_vision_img.png"
    os.makedirs("d:/AgentOS/tmp", exist_ok=True)

    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (400, 300), color=(240, 240, 240))
        draw = ImageDraw.Draw(img)
        # Draw a blue button at (150, 100) -> (250, 140)
        draw.rectangle([150, 100, 250, 140], fill=(0, 120, 215))
        draw.text((170, 115), "Submit", fill=(255, 255, 255))
        img.save(test_img_path)
        print(f" -> Created test image at {test_img_path}")
    except Exception as e:
        print(f" -> PIL image creation skipped: {e}")

    # Verify grid overlay generation
    overlay = client._add_grid_overlay(test_img_path)
    print(f" -> Grid overlay generated at {overlay}")
    assert os.path.exists(overlay)

    # Test coordinate mapping calculation
    px, py = client._grid_to_pixels(3, 4, 400, 300, 10)
    print(f" -> Grid (3,4) mapped to pixels: ({px}, {py})")
    assert px == 180 and py == 105

    print("\n=== VISION PIPELINE LOCAL TESTS PASSED ===")

if __name__ == "__main__":
    asyncio.run(test_vision())
