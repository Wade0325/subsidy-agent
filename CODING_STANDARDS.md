# 程式碼規範

review 時對照這份檔檢查 diff。每條規範後面附理由，判斷邊界情況時以理由為準。能機械檢查的規則改寫成檢查（後端在 `tests/unit/test_conventions.py`，前端在 `frontend/eslint.config.js`），不列在這裡。

## 問答的改動在兩種問答模式都要能動

改到提示、引用、核對、串流事件或使用者看得到的選項時，檢索模式與全語料模式（`RENT_CHAT_MODE=rag`、`fullcontext`）都要能動。檢索模式的流程在 `backend/app/main.py` 的 `_rag_events`，全語料模式在 `backend/app/chat/fullcontext.py` 的 `fullcontext_events`；兩邊都要的規則寫在 `backend/app/chat/guard.py`，不各寫一份。

**理由**：開發時多半只跑其中一種，另一種壞掉不會有人當場發現。金額的防護曾經只接在檢索模式，全語料模式照樣替使用者算出金額，還算錯（24580a9）。

**已由測試檢查**：`tests/integration/test_chat_api.py` 用假的 LLM 在兩種模式各跑一次，檢查事件的順序、引用指得到原文的句子，以及編造的金額與個案判定都不會送到畫面。新加的行為是否兩邊一致，仍要 review 時判斷。

## 新增規則表的數字時，同時寫對帳測試

`backend/app/calc/` 底下的每個金額、比率、級距與年齡，都要有測試從 `reference/laws/` 的原文解析出來比對，而且要對到是哪一個欄位，不能只確認數字有出現。沒辦法直接比對的條件，寫成邊界值的測試（例如 39、40、41 歲）。

**理由**：數字是人工從附表抄下來的，抄錯時程式照樣跑得過，使用者拿到的就是錯的金額（ADR 0002）。只比「數字有沒有出現」時，兩欄對調也抓不到。

**已由測試檢查**：`tests/unit/test_rules_conformance*.py` 檢查現有的數字。新加的數字沒有測試時不會有東西失敗，要 review 時看。

## 日誌不寫使用者的內容

後端的日誌與瀏覽器的 Console 只寫欄位名稱、數量、來源與錯誤的種類。使用者填的值在任何等級都不寫；提問、改寫的查詢與模型的輸出只寫在 `logger.debug`；例外用 `logs.failure(exc)`（`backend/app/logs.py`）。

**理由**：使用者回報問題時會把視窗的訊息貼到公開的 Issue，寫進日誌就等於公開（ADR 0005）。例外的訊息常帶著輸入的值，例如 Pydantic 的 `input_value`。

**已由測試檢查**：`tests/unit/test_conventions.py` 檢查日誌有沒有直接寫例外；`tests/integration/` 與 `frontend/e2e/smoke.spec.ts` 用只出現在使用者內容裡的數字走過主要流程。那些流程走不到的日誌，要 review 時看。

## 查規則的工具只收查表條件

代理檢索的工具（`backend/app/chat/tools.py`）只能用縣市、行政區、級距、加碼類別這類條件查規則表，不收年齡、所得、婚姻這類使用者的屬性，也不回傳「這個人符不符合」。

**理由**：收了使用者的屬性，模型就會替使用者編出沒說過的事實來湊齊參數，再把結果說成結論（ADR 0001）。

**已由測試檢查**：`tests/unit/test_agentic.py` 檢查現有工具的參數名稱。換個名字傳個人資料的工具，要 review 時看。
