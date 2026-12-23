---
name: deployment
title: mklab-stock Deployment
description: GitHub Pages 部署流程。透過 GitHub Actions 自動部署，無需本地 Node build。當用戶要求「部署/發布/上 GitHub Pages」時使用。
version: 1.0
---

# Deployment（部署）

本專案 GitHub Pages 原生部署，零 Node.js Build。

## 流程

1. 資料更新：`skills/data/fetch_data.py`、`skills/data/build_digest.py`
2. 品質門禁：`skills/qa-gate/qa_gate.py` → ALLOW DEPLOY
3. 推送 main → `github-pages.yml` 先呼叫 `qa-gate.yml` 檢查同一個 commit，通過才執行 `scripts/build_pages.py` 建置並部署；沒通過時網站停在上一版
4. 手動項目（Chart/視覺）由 Agent 以瀏覽器確認

## 原則

- Fork First：clone 即跑
- 根目錄 HTML 即正式網站
- 不得依賴 Node.js Production Build
- 不得破壞 GitHub Pages / Fork First

## Workflow 職責

- `daily-update.yml`：定時抓資料 → 更新 data/ → 提交。以 GITHUB_TOKEN 提交不會觸發 push workflow，因此由 `github-pages.yml` 在它成功結束後接著檢查並部署
- `qa-gate.yml`：PR 時直接觸發，main 由 `github-pages.yml` 呼叫；跑測試與 `skills/qa-gate/qa_gate.py`（含 HTML 結構檢查）
- `github-pages.yml`：PR 只做建置檢查（build-check）；main 檢查通過才部署

每頁共用的頁首／抽屜／頁尾由 `assets/js/page-shell.js` 與 `assets/js/mklab-core.js` 在瀏覽器端注入，不需要同步腳本。
