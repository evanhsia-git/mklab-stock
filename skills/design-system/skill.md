---
name: design-system
title: mklab-stock Design System
description: UI/Theme 規範。定義 Design Token、顏色語意（紅=漲/綠=跌）、字體、間距、Dark/Light 模式。當用戶調整顏色/字體/版面/元件樣式時使用。
version: 1.0
---

# Design System（設計系統）

## 核心原則

- **Design Token 優先**：所有顏色/間距用 `var(--*)`，禁止硬寫
- **漲跌語意**：紅色 = 上漲，綠色 = 下跌（台股慣例）
- **Dark / Light 雙模式**：由 `data-theme` 切換
- **Web Components 相容**：樣式不依賴特定框架，輸出標準 HTML/CSS

## 顏色 Token

| Token | 用途 | Dark | Light |
|---|---|---|---|
| `--up` | 上漲紅 | `#f87171` | `#dc2626` |
| `--down` | 下跌綠 | `#4ade80` | `#16a34a` |
| `--bg` | 背景 | `#0b0e14` | `#ffffff` |
| `--fg` | 文字 | `#e5e7eb` | `#1f2937` |
| `--card` | 卡片 | `#111827` | `#f3f4f6` |
| `--muted` | 次要文字 | `#9ca3af` | `#6b7280` |

## 漲跌幅顯示規則

卡片漲跌使用 `.card-val.up` / `.card-val.down`、`.card-sub.up` / `.card-sub.down` 套用紅綠。

## 介面規則

1. 所有顏色來自 Design Token（`var(--*)`），禁止硬寫 `#hex` 於核心樣式
2. 漲跌：紅=漲、綠=跌
3. 元件優先使用 `<mklab-*>` Web Components
4. 響應式：mobile.css 處理窄屏
5. 字體系統一致，不混用多套
6. 間距使用統一尺度（4/8/12/16/24px）
7. Dark/Light 雙主題必須皆可用
