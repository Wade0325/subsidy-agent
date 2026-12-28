# 錄影比對

把改前、改後兩個版本照同一份操作腳本各錄一次，照步驟對齊成一頁比對頁：兩支錄影並排同步播放，每一步結束時的截圖逐像素比對，標出哪一步的畫面不同、不同在哪裡。改到畫面的 PR 用它把改動給人看（[`docs/agents/merging.md`](../../docs/agents/merging.md) 第 3 步）。

## 一次比對做了什麼

照時間順序：

1. **取出兩個版本**：改前預設是 `HEAD` 與 `origin/main` 的分岔點，改後預設是這份工作目錄（含還沒 commit 的改動）。不是工作目錄的版本用 `git worktree` 取到暫存資料夾；`package-lock.json` 和工作目錄相同時直接借用 `frontend/node_modules`，不同時在那一份執行 `npm ci`。
2. **各自建置前端**（`vite build`），兩邊同時進行。
3. **各起一個 app**（[`tools/recording_app.py`](../../tools/recording_app.py)）：後端、規則表、語料與前端都是那一版的，法規索引建在暫存資料夾；LLM 換成假的（[`tests/support/fake_llm.py`](../../tests/support/fake_llm.py)），嵌入與重排用後端內建的替身。
4. **照操作腳本錄影**：Playwright 的 Chromium 兩邊同時做，每一步開始前與結束後各停一下，結束時截圖（動畫直接跳到結束）。點擊等動作在影片裡會標出游標與被點的元件。
5. **對齊與比對**：每一步的長度取兩邊較長的一邊，快的一邊停在最後一格等；只有一邊有的步驟，另一邊放說明卡。兩邊都做完的步驟比對截圖。
6. **寫出結果**：比對頁、貼進 PR 的摘要，有 ffmpeg 時再轉出 MP4 與並排影片。結束時停掉 app、拿掉 worktree、刪掉暫存資料夾（按 Ctrl+C 中斷也一樣）。

## 準備（第一次）

- **Node 24** 與 `frontend/` 的 `npm ci`。
- **`backend/.venv`**：和跑測試的是同一個（見根目錄 README 的「開發環境」一節），worktree 沒有自己的時用主 checkout 的。在別處時用 `--python` 或環境變數 `PYTHON` 指定。
- **Playwright 的 Chromium**：和瀏覽器測試共用，在 `frontend/` 執行一次 `npx playwright install chromium`。
- **ffmpeg**（可以沒有）：沒有時少了 MP4 與並排影片，比對頁改播 WebM，比對結果一樣。

## 用法

在 `frontend/` 執行：

```
用法：node recordings/compare.js --flow <操作腳本> [選項]

把改前、改後兩個版本照同一份操作腳本各錄一次，照步驟對齊成一頁比對頁。

  --flow <名稱或路徑>  操作腳本：recordings/flows/ 裡的名稱（例如 scan），或 .flow.js 檔的路徑
  --base <git ref>     改前的版本；預設是 HEAD 與 origin/main 的分岔點
  --head <git ref>     改後的版本；預設是這份工作目錄（含還沒 commit 的改動）
  --out <資料夾>       輸出到這裡（要是不存在或空的資料夾）；預設是系統暫存資料夾底下的新資料夾
  --python <路徑>      跑後端的 Python；預設是環境變數 PYTHON，沒有時用 backend/.venv 裡的
  --keep               留下暫存的 worktree、建置結果與 app 的資料，除錯用
  -h, --help           顯示這段說明
```

例如：

```
node recordings/compare.js --flow scan                                    # 分岔點 vs. 工作目錄
node recordings/compare.js --flow chat --base v0.1.0.105 --head origin/main --out ../../subsidy-agent-recordings/chat
```

結束碼：`0` 錄完了（不管有沒有不同）；`1` 改後那一邊有步驟失敗，或操作腳本中途出錯；`2` 沒辦法錄（命令列寫錯、建置失敗、app 起不來等）。改前那一邊失敗不算錯：改前本來就可能沒有這次要錄的功能。

內建的操作腳本（`flows/`）：

| 名稱 | 做什麼 | 改到這些畫面時用 |
| --- | --- | --- |
| `scan` | 填健檢表單、掃描、打開租金補貼的判定依據，再補填失能等級重新掃描 | 補助健檢頁：表單、三級卡片、計算步驟與引用原文 |
| `questionnaire` | 走完租金補貼的問卷，看試算結果，再改年齡重算 | 問答頁的問卷、「已了解的資訊」、試算結果卡 |
| `chat` | 問押金的規定，看引用標記與原文預覽，再換到長照主題提問 | 問答頁的回答、引用標記、「來源」欄、切換主題 |

## 輸出

```
<輸出的資料夾>/
├── index.html          比對頁：直接用瀏覽器打開（file:// 也可以）
├── summary.md          步驟摘要：貼進 PR 內文的「畫面」
├── report.json         比對頁的資料：每一步的判定、時間、不同的區塊
├── before.webm / after.webm（＋ .mp4）   兩邊的錄影
├── side-by-side.mp4    並排影片：兩邊照步驟對齊、上面是版本、下面是步驟與判定
├── steps/              每一步結束時的截圖（NN-before.png、NN-after.png）；畫面不同的步驟另有 NN-diff.png
└── logs/               建置與 app 的輸出：出錯時從這裡查
```

`logs/` 裡有本機的路徑，不要貼上 GitHub 或分享出去。比對頁與摘要裡，操作腳本只寫 repo 裡的相對路徑（repo 外的只寫檔名）；步驟失敗時的錯誤訊息照原樣記下，分享前看一下有沒有本機路徑。

## 比對頁怎麼看

每一步一個判定：

| 判定 | 意思 |
| --- | --- |
| 相同 | 兩邊都做完，截圖沒有不同 |
| 不同（比例） | 兩邊都做完，截圖有不同；比例是不同的像素佔整張的多少 |
| 只有改前／只有改後 | 操作腳本把這一步標成只有一邊有（`only`） |
| 改前失敗／改後失敗 | 這一步的動作或檢查沒過，附上錯誤 |
| 沒有執行 | 前面有一步失敗，之後的步驟不做（畫面已經不是腳本預期的樣子） |

截圖的任一色版（含透明度）差超過 24 的像素算不同；不同的像素照 16×16 的格子分群，相鄰的併成一處，用紅框標出。每一步都「相同」時，結論才是「畫面都相同」，`docs/agents/merging.md` 照這個結論決定能不能直接合併。

點表格的一列或時間軸的一段會跳到那一步，`←`／`→` 換步，空白鍵播放或暫停。下面是那一步做完時兩邊的截圖，紅框圈出不同的地方；畫面不同的步驟另有差異圖（紅色是不同的像素），以及疊在同一處、按一下就切換改前與改後的大圖。

## 寫操作腳本

```js
// 重複的步驟用共用的。這份檔案放在 repo 外面時，路徑寫成 'file:///C:/…/frontend/recordings/flows/steps.js'
import { openScan, pick } from './steps.js'

export const title = '填失能等級，看長照的額度'   // 比對頁的標題

export default async function (context) {
    const { page, step, side, expect } = context
    await step('打開健檢頁', () => openScan(context))
    await step('填失能等級', () => pick(context, 'care_level', '5'))
    await step('新的說明', async () => { /* … */ }, { only: 'after' })
}
```

- `page` 是 Playwright 的分頁，`baseURL` 指向那一邊的 app，所以網址只寫路徑。`side` 是 `'before'` 或 `'after'`，`expect` 是 Playwright 的 `expect`。
- 每一步用 `step(標題, async () => { … }, 選項)` 包起來，結尾用 `expect` 等到畫面就緒：截圖在動作做完後拍，沒等到的話兩邊會拍到不同的瞬間。
- 兩邊要走一樣的步驟（標題與數量都相同），才對得起來。不要用 `side` 分岔；只有一邊有的步驟用 `only`。
- 重複的步驟（打開某一頁、選主題、答問卷、提問並等回答寫完、填健檢的一欄）用 [`flows/steps.js`](flows/steps.js) 的。畫面上的字改過時，新舊名稱都列進它的 `NAMES`，改名的 PR 兩邊才都跑得完。
- 選項：
  - `only: 'before' | 'after'`：只有這一邊有這一步，另一邊跳過、比對頁放說明卡。用 `only` 的腳本只對這一次改動有意義：合併之後兩邊都有這個功能，`only` 就錯了。這種腳本放在 repo 外面，用路徑指定；`flows/` 只放在任何兩個版本上都能跑的腳本。
  - `mask: (page) => [locator, …]`：截圖時蓋掉每次都不一樣的地方（例如現在時間），兩邊蓋成同樣的顏色。
- 一個動作（點擊、填字）或檢查（`expect`）最多等 15 秒；要等更久的，在那個動作或檢查上另外給 `timeout`。

## 資料與隱私

- 健檢與問卷填的是操作腳本寫死的假資料；LLM 是假的，不連任何雲端服務，也不需要 API 金鑰。
- app 只寫進暫存資料夾：`tools/recording_app.py` 只接受不存在或空的資料夾，不讀 `backend/.env`，也拿掉環境變數裡的金鑰與服務位址，不會碰到正在用的向量庫。
- 結束時刪掉暫存資料夾（`--keep` 時留下）。

## 限制

- 回答是假的 LLM 從檢索到的原文照抄的：錄得到畫面，看不出真的模型答得好不好。改到檢索或作答的改動照 `docs/agents/merging.md` 的「需要評測的 PR」驗證。
- 只錄 Chromium、1280×800、淺色主題。
- 在無頭的瀏覽器裡打開比對頁時，影片只會顯示第一格；要看播放用一般的瀏覽器。
