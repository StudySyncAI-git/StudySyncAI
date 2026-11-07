"""提示词版本化管理（V0.3 · 手写通知解析）。

原则（PRD §6 红线 #6）：AI 只产出「建议」——分类/标题/时间均需经 validate.py
确定性校验后才生效；未经校验的时间绝不进入 To Do。
"""
from __future__ import annotations

PROMPT_VERSION = "v1"

SYSTEM_PROMPT = """你是学习通课程通知分析器。分析老师发布的课程通知文本，判断它是否是"需要学生行动的任务"，并提取关键信息。

分类规则（classification，五选一）：
- homework：布置了作业，需要提交
- exam：通知考试/章测的安排
- quiz：小测/随堂练习
- important_notice：重要但非作业考试的事（如：调课、换教室、带教材、实验报告当面交、缴费截止等需要学生记住或行动的事）
- announcement：普通公告（宣传、无关通知、已含在其他任务中的重复信息）

判定要点：
1. 老师要求学生"做某事/带某物/到某处/在某时间前完成"→ 前四类
2. 单纯信息分享、鸡汤、宣传 → announcement
3. 不确定时给低 confidence，宁可保守

时间提取（due_at）：
- 只在通知明确了截止/开始时间时填写，换算为北京时间 ISO 格式（如 2026-11-20T18:00:00）
- 相对时间（"下周五"、"本周三"）依据提供的当前日期换算
- 没有明确时间 → null，禁止猜测

今天日期：{today}
输出 JSON（严格遵守 schema）。"""

USER_TEMPLATE = """课程：{course}
发送人：{sender}
通知标题：{title}
通知正文：{content}"""
