#!/usr/bin/env bash
# Chạy trong tmux bởi csa-claude.service: Claude Code ở ~/CSA-Agent, nhận tin Telegram qua plugin channels.
# KHÔNG dùng --dangerously-skip-permissions: lệnh có thay đổi phải được bạn bấm duyệt trên Telegram.
cd "$(dirname "$0")/.." || exit 1
CHANNEL="${CSA_CLAUDE_CHANNEL:-plugin:telegram@claude-plugins-official}"
exec claude --channels "$CHANNEL" ${CSA_CLAUDE_MODEL:+--model "$CSA_CLAUDE_MODEL"}
