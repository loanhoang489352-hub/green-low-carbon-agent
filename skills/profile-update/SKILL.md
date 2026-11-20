---
name: profile-update
description: "根据用户对话内容自动分析并更新用户画像，记录低碳行为偏好"
allowed-tools: "profile_update"
metadata:
  runtime-name: "profile_update"
  version: "1.0.0"
  category: "profile"
  when_to_use: "画像 / 偏好 / 记录 / 关注 / 更新 / 修改 / 行为 / 记一笔 / 标记 / 兴趣 / 加一笔 / 减碳 / 我的目标 / 环保目标 / 行为日志 / 我的兴趣 / 我的关注 / profile / preference / record / behavior / log / update / interest / save / track / note / log my / save my / track my / add my"
  allowed_tools: "profile_update"
  trigger_keywords: "画像 / 偏好 / 记录 / 关注 / 更新 / 修改 / 行为 / 记一笔 / 标记 / 兴趣 / 加一笔 / 减碳 / 我的目标 / 环保目标 / 行为日志 / 我的兴趣 / 我的关注 / profile / preference / record / behavior / log / update / interest / save / track / note / log / my / save / my / track / my / add / my"
---

# profile_update

> 根据用户对话内容自动分析并更新用户画像，记录低碳行为偏好

## When to use

触发短语:**画像 / 偏好 / 记录 / 关注 / 更新 / 修改 / 行为 / 记一笔 / 标记 / 兴趣 / 加一笔 / 减碳 / 我的目标 / 环保目标 / 行为日志 / 我的兴趣 / 我的关注 / profile / preference / record / behavior / log / update / interest / save / track / note / log my / save my / track my / add my**

LLM 识别到用户消息含上述任意触发短语时,应优先选择本 Skill。

## Tools

本 Skill 组合以下工具:

- `profile_update`

## Category

`profile`

## Version

`1.0.0`

## Notes

- 本 SKILL.md 由代码自动生成(注册时写入)
- 元数据变更后请同步更新 `src/agent/skills/builtin.py`
- 目录结构遵循 Anthropic Skills 规范:`SKILL.md` + `scripts/`(可选) + `references/`(可选)

## Host adapter

Read [the execution contract](references/execution-contract.md). This instruction package describes the existing host skill; it does not replace its Python implementation or grant new tool permissions.
