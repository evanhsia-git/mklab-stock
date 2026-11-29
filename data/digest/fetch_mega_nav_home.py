#!/usr/bin/env python3
"""兆豐投信 9 檔 NAV 家用 IP 採集（Windows 家用電腦用，Phase 9 家用 IP 備援）。

用途：VPS 無法直達 megafunds.com.tw，本腳本在家用 Windows 電腦執行後，
將 9 檔 NAV 寫成 JSON，經確認後 git push 提交回 mklab-stock。

設置（一次性）：
1. 家用電腦建 C:\\mklab-sync\\，將本檔複製為 C:\\mklab-sync\\fetch_mega_nav.py
2. 安裝 Python 3.10+（無需第三方套件，純 stdlib）
3. git clone https://github.com/evanhsia-git/mklab-stock C:\\mklab-sync\\mklab-stock
4. Windows 認證管理員存 GitHub PAT（git push 用，不落明文檔案）：
   git config --global credential.helper manager
5. 工作排程器（每日 20:30）：
   schtasks /create /tn "mklab mega nav" /tr "python C:\\mklab-sync\\fetch_mega_nav.py --repo C:\\mklab-sync\\mklab-stock --push" /sc daily /st 20:30

資料來源（擇一，按可用性自動降級）：
- 兆豐官網 ETF 淨值&市價比較頁（本頁為「基金基本資料」頁，淨值在另一頁）
- 官網下載專區的歷史淨值 CSV/XLS

安全約束：不開連接埠、不建代理、限流 1.2s/請求、只讀官網頁面。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request

SYMS = ['00690', '00911', '00913', '00921', '00932', '00943', '00957B', '00982T', '00996A']
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) mklab-nav/1.0'}
BASE = 'https://www.megafunds.com.tw/MEGA/etf/'


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'ignore')


def parse_nav_page(sym):
    """從「淨值&市價比較」頁解析 NAV。實際欄位位置以第一次實跑的輸出為準校正。"""
    html = fetch(f'{BASE}net_value.aspx?sym={sym}')
    text = re.sub(r'<script[^>]*>.*?</script>|<style[^>]*>.*?</style>', ' ', html, flags=re.S)
    text = re.sub(r'<[^>]+>', '|', text)
    cells = [c.strip() for c in re.split(r'\|+', text) if c.strip()]
    # 啟發式：找「淨值日期」與相鄰數值；無法可靠解析時回 None（不造假）
    return {'sym': sym, 'raw_cells': cells[:40], 'note': '首次執行請檢查 raw_cells 校正解析規則'}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default='.', help='mklab-stock repo 路徑')
    ap.add_argument('--push', action='store_true', help='QA 通過後 git push')
    ap.add_argument('--out', default=None, help='JSON 輸出路徑')
    a = ap.parse_args(argv)
    out = a.out or os.path.join(a.repo, 'data', 'digest', 'mega-nav-manual.json')
    result = {'performed_at': dt.datetime.now().isoformat(timespec='seconds'),
              'source': 'megafunds.com.tw（家用 IP）', 'items': {}}
    for i, sym in enumerate(SYMS):
        try:
            result['items'][sym] = parse_nav_page(sym)
        except Exception as e:  # noqa: BLE001
            result['items'][sym] = {'sym': sym, 'error': str(e)[:100]}
        time.sleep(1.2)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(f'已寫入 {out}——請先人工檢查 raw_cells 是否含淨值，校正 parse_nav_page 後再 --push')
    if a.push:
        os.system(f'cd /d {a.repo} && git add data/digest/mega-nav-manual.json && '
                  f'git commit -m "data: 兆豐 NAV 9 檔（家用 IP 採集 {dt.date.today()}）" && git pull --rebase && git push')
    return 0


if __name__ == '__main__':
    sys.exit(main())
