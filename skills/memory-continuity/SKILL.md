---
name: memory-continuity
description: "跨会话长期记忆检索、历史归档回溯与显式记忆写入；严格遵守账号隔离、撤回/遗忘墓碑与示例零落库红线。"
allowed-tools: "memory_search memory_remember"
allow_implicit_invocation: true
metadata:
  runtime-name: "memory_continuity"
  version: "1.0.0"
  category: "memory"
---

# 跨会话记忆检索与显式记忆管理

## 适用范围

用于用户询问历史对话、既往偏好/预算回溯，以及用户明确要求记住或更正个人长期信息时。

## 工作流程

1. 回答历史偏好或既往对话前，必须先调用 `memory_search` 核查，严禁凭空编造或跨账号串用。
2. 用户明确要求记住时，确认非示例/假设/试用语句后再调用 `memory_remember` 落盘并复述已记住内容。
3. 涉及撤回、否定更正或账号边界核查时按需加载 [撤回与隔离合同](references/retraction-and-isolation.md)。
