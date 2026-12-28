---
status: accepted
date: 2026-12-28
---

# 版本號用 vA.B.C.N，每次合併打 tag，按按鈕發測試版、轉正式版

照 AI_translate 的做法（它的 ADR 0012）：main 的每個 commit 都有版本號，發布前先公開測試版，通過固定流程後由同一個檔案原地轉成正式版，使用者拿到的 zip 就是測過的那一個。版本號由 workflow 算，不必有人記得上一版是幾號。

## 版本號

- 寫成 `vA.B.C.N`，例如 `v0.1.1.106`。
- **N**：這個 commit 是 main 上的第幾個 commit（`git rev-list --count --first-parent`），只增不減，包版後也不歸零。main 只准用合併進來、不准 force push，同一個 commit 的 N 永遠不變；只看 N 就找得到 commit。
- **C**：包版的次數。包版時 C = 同一個 A.B 已有的最大 C + 1，第一次是 1；commit 的 tag 帶「比它早的包版裡最大的 C」，還沒包過版時是 0。
- **A.B**：寫在 `tools/versioning.py` 的 `BASE`，只用 PR 改，從 0.1 開始。A = 0 表示還在公開測試期，使用者宣布結束才變 1。A 或 B 一變，C 從 0 重來，N 照算。
- 例子：`v0.1.0.105` →（合併）`v0.1.0.106` →（包版）`v0.1.1.106` →（合併）`v0.1.1.107`。

## tag

- **commit 的 tag**（lightweight）：每次合併到 main，由「合併時打 tag」（`.github/workflows/tag-main.yml`）建。從 main 的第 105 個 commit 開始，也就是導入這套流程的那一次合併，之前的不補；某次執行失敗或被取代時，下一次從最新的往回補。
- **留空號**：GitHub 不讓 Actions 的內建權杖（`GITHUB_TOKEN`）在 `.github/workflows` 和 main 最新的 commit 不同的 commit 上建 tag。往回補時碰到這種 commit 就不建，在那次執行留一個警告，版本號照算、那個號碼空著。GitHub 沒有文件寫這條規則，是 AI_translate 實際遇到之後推論的。
- **包版 tag**（annotated）：按下「發測試版」時就建，和同一個 commit 的 commit tag 並存（`v0.1.0.106` 與 `v0.1.1.106`）。
- repo 有一條規則限制 `v*` tag 的更新與刪除，不限制建立：GitHub Actions 加不進規則的可略過名單，限制建立就打不了 tag。tag 建了就不能移動或刪除，版本號和 commit 的對應永遠不變。

## 發布

- **發測試版**（`.github/workflows/release.yml`，只能手動觸發、只從 main）：算版本號、建包版 tag、跑完整的 CI、建置，以 Pre-release（預發布）公開，標題寫「（測試中）」。試跑一樣跑 CI、建置與首次啟動，但不建 tag、不發布，可以選 main 以外的分支。
- **發布前固定流程**：列在 README 的「版本號與發版」一節。
- **轉正式版**（`.github/workflows/promote.yml`）：通過時，同一個 Release 改成正式版並標成 Latest；附件與 tag 都不動。沒通過時留在 Releases 頁、仍是 Pre-release，標題改成「（未通過，請勿使用）」，修好之後重新包版。
- 代理不在本機或用 git 建立、推送 tag。「發測試版」與「轉正式版」只在使用者明確要求時才觸發：Pre-release 一發就公開，轉正式版會換掉 Latest。試跑不公開任何東西，代理可以自己跑。

## 考慮過的選項

- **Windows 免安裝的 exe**（AI_translate 的發布形式）：這個專案沒有要編譯的東西，也不綁 Windows；一份所有平台都能用的 zip 就夠，代價是使用者要先裝 Python。
- **只算不打 tag，只有包版打**：Tags 分頁短，但看 commit 的版本號要多查一步。
- **SemVer 的三段**：要有人判斷每次改動該加哪一段，也看不出是哪個 commit。

## 後果

- 包版一定讓 C 加 1，`v0.1.0.N` 只出現在 commit 上，不會有對應的 Release。
- Tags 分頁每次合併多一個 tag。commit 的 tag 和包版 tag 寫法一樣，分辨要看有沒有對應的 Release，或 tag 是不是 annotated。
- commit 的 tag 不保證每個 N 都有（見上面的「留空號」）：要找某個 N 的 commit，數 `git rev-list --first-parent main`，不靠 tag。
- 四段的版本號不是 SemVer，不寫進 `frontend/package.json`；轉正式版時明確帶 `make_latest=true`。
