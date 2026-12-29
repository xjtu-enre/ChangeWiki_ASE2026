import os
from dotenv import load_dotenv

load_dotenv()  # 加载.env文件

class QwenConfig:
    API_KEY = os.getenv("DASHSCOPE_API_KEY")
    BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    # MODEL = "qwen2.5-14b-instruct"
    # MODEL = "qwen3-14b"
    # MODEL = "deepseek-v3.2"
    MODEL = "qwen3.5-plus"
    # MODEL = "kimi-k2.5"
