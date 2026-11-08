# -*- coding: utf-8 -*-
"""探测：计划生成的 AI 原始回复形态（JSON 在 content 还是 reasoning 末尾）"""
import httpx

from app.core import security
from app.core.settings_service import effective_settings
from app.db import make_session

db = make_session()
s = effective_settings(db)
print("model:", s.llm_model, "| base:", s.aihubmix_base_url)
key = security.get_secret(security.K_AI_KEY) or s.aihubmix_api_key

SYS = ("你是学习规划助教，把任务拆成3~5步。只输出一个 JSON 数组"
       "（用 ```json 围栏包裹），格式：[{\"title\": \"步骤\",\"note\": \"说明\"}]")
r = httpx.post(
    f"{s.aihubmix_base_url}/chat/completions",
    headers={"Authorization": f"Bearer {key}"}, timeout=120,
    json={"model": s.llm_model, "temperature": 0.3, "max_tokens": 900,
          "messages": [{"role": "system", "content": SYS},
                       {"role": "user", "content": "任务：背单词打卡，每天50个词，截止一周后"}]})
msg = r.json()["choices"][0]["message"]
content = msg.get("content") or ""
reasoning = msg.get("reasoning_content") or ""
print("content len:", len(content), "| reasoning len:", len(reasoning))
print("=== content 全文 ===")
print(content)
print("=== reasoning 末 400 字 ===")
print(reasoning[-400:])
db.close()
