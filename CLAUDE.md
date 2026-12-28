這是公開發布給一般民眾的正式產品：金額與資格要對得回官方原文，程式要可維護、要有測試；使用者填的個人資料優先於便利。

- 一律使用繁體中文回覆：說明、註解、文件、issue、PR 與 commit 都用繁體中文，程式碼、指令與識別名稱維持原文，`.claude/skills/` 與 `docs/agents/` 裡 skill 的設定檔（`domain.md`、`issue-tracker.md`、`triage-labels.md`）也是。
- 有任何不確定的地方，先上網查詢正確資料再回答，不可憑印象或臆測作答；回覆中註明依據的來源，讓資訊可被查證。查詢後仍無法確定時，明確說明「無法確認」，不要編造答案。
- 碰到領域用語時先讀 `GLOSSARY.md`；中文的文件、issue 與 commit 用它的中文詞，程式識別名稱與英文文字用括號裡的英文名稱。動手前讀 `docs/adr/` 裡和這次要動的範圍有關的決策，輸出和它衝突時要明講。
- 從開工到合併照 `docs/agents/merging.md` 自己走完：開工前與合併前各讀一次。
- 個人資料與敏感資料不能上 GitHub：檔案、commit 訊息與作者信箱、PR、issue 與留言都算，推上去就公開了，刪掉也還看得到。包括維護者的信箱與電腦上的使用者名稱、自己的主機與內部網址、金鑰，以及任何人填過的內容。`tools/personal_data.py` 擋得下有固定寫法的；姓名、地址與截圖裡的字要自己看過。不確定算不算時先問，不自己當作沒關係。
- 執行、測試與評測的指令，以及目錄與版本，都在 `README.md` 的「開發者指南」。Python 用 `backend/.venv` 裡的那一個。
- 實驗、研究筆記、報告與評測結果寫在研究區：主 checkout 旁邊的 `subsidy-agent-lab/`（主 checkout 是 `git rev-parse --path-format=absolute --git-common-dir` 的上一層，研究區和它放在同一層），不在 git 裡，沒有就建一個。wayfinder 的 research 票照 skill 寫在 `research/<名稱>` 分支，push 但不開 PR。

## Agent skills

### Issue tracker

issue 放在 GitHub 的 `Wade0325/subsidy-agent`，用 `gh` 操作。見 `docs/agents/issue-tracker.md`。

### Triage labels

沿用預設的五個流程標籤，名稱不變。見 `docs/agents/triage-labels.md`。

### Domain docs

單一上下文：根目錄的 `GLOSSARY.md` 加 `docs/adr/`。見 `docs/agents/domain.md`。
