import asyncio
from brain.epsilon_client import EpsilonClient

async def test():
    client = EpsilonClient()
    print("Testing generate on FAST tier...")
    try:
        res = await client.generate("Write hello world in python", tier="fast")
        print("\nResult from Epsilon Brain:")
        print(res[:200] + "...")
        print(" -> Epsilon Brain Server Test Passed!")
    except Exception as e:
        print(f"Error during generate: {e}")

if __name__ == "__main__":
    asyncio.run(test())
