import "./style.css";
import {
  apiGetMeta,
  apiPostChatStream,
  apiPostEstimate,
  type CalcResult,
  type Citation,
  type CorpusTopic,
  type EstimatePayload,
  type Meta,
} from "./api";

// 命名慣例：DOM 參照 el 前綴、UI 建構 render 前綴、事件提交 commit 前綴；
// form 的 key 為 snake_case（對齊後端），其餘 camelCase。

function logFlow(message: string, ...rest: unknown[]): void {
  console.info(`%c[flow] ${message}`, "color:#7c5cff", ...rest);
}

const form: Partial<EstimatePayload> = {
  newlywed: false,
  marriage_after_115: false,
  num_children: 0,
  has_post_115_newborn: false,
  disadvantage: "none",
  social_disadvantage: false,
};
const displayValues: Record<string, string> = {};
const answeredIds = new Set<string>();
let meta: Meta | null = null;
let questionIndex = 0;
let lastResultEl: HTMLElement | null = null;

interface Choice {
  label: string;
  set: Partial<EstimatePayload>;
  display: string;
}
interface Question {
  id: string;
  panelLabel?: string;
  prompt: string;
  // 依已收集答案動態產生題目文字（如所得題帶入門檻）；無法計算時回退 prompt
  promptFn?: () => string;
  kind: "county" | "district" | "choice" | "number";
  choices?: Choice[];
  placeholder?: string;
  applyNumber?: (value: number) => void;
  panelValue?: () => string;
  when?: () => boolean;
}

function promptText(question: Question): string {
  return question.promptFn?.() ?? question.prompt;
}

const yesNoChoices = (
  field: keyof EstimatePayload,
  yes: string,
  no: string,
): Choice[] => [
  { label: yes, set: { [field]: true } as Partial<EstimatePayload>, display: yes },
  { label: no, set: { [field]: false } as Partial<EstimatePayload>, display: no },
];

const QUESTIONS: Question[] = [
  { id: "county", panelLabel: "租屋縣市", prompt: "你在哪個縣市租屋？", kind: "county" },
  {
    id: "district",
    panelLabel: "行政區",
    prompt: "你租屋在哪一個行政區？（此縣市補貼金額依區而定）",
    kind: "district",
    when: () =>
      !!meta &&
      Object.prototype.hasOwnProperty.call(meta.district_counties, form.county as string),
  },
  {
    id: "age",
    panelLabel: "年齡",
    prompt: "你今年幾歲？",
    kind: "number",
    placeholder: "例如 28",
    applyNumber: (value) => (form.age = value),
    panelValue: () => `${form.age} 歲`,
  },
  {
    id: "marital",
    panelLabel: "婚姻狀態",
    prompt: "你的婚姻狀態是？",
    kind: "choice",
    choices: [
      { label: "未婚 / 單身", set: { married: false, newlywed: false }, display: "未婚" },
      {
        label: "已婚・2 年內新婚（115 年後登記）",
        set: { married: true, newlywed: true, marriage_after_115: true },
        display: "新婚（115後登記）",
      },
      {
        label: "已婚・2 年內新婚（114 年底前登記）",
        set: { married: true, newlywed: true, marriage_after_115: false },
        display: "新婚（114前登記）",
      },
      {
        label: "已婚・結婚逾 2 年",
        set: { married: true, newlywed: false },
        display: "已婚・非新婚",
      },
    ],
  },
  {
    id: "num_children",
    panelLabel: "未成年子女",
    prompt: "你有幾名未成年子女？（含胎兒；沒有請填 0）",
    kind: "number",
    placeholder: "例如 0",
    applyNumber: (value) => (form.num_children = value),
    panelValue: () => `${form.num_children} 名`,
  },
  {
    id: "has_post_115_newborn",
    prompt: "其中是否有 115 年 1 月 1 日以後出生的新生兒？（影響加碼倍數）",
    kind: "choice",
    when: () => (form.num_children ?? 0) > 0,
    choices: yesNoChoices("has_post_115_newborn", "有", "沒有"),
  },
  {
    id: "disadvantage",
    panelLabel: "經濟弱勢身分",
    prompt: "家庭是否具低收入戶或中低收入戶身分？",
    kind: "choice",
    choices: [
      { label: "皆無", set: { disadvantage: "none" }, display: "無" },
      { label: "中低收入戶", set: { disadvantage: "mid_low_income" }, display: "中低收入戶" },
      { label: "低收入戶", set: { disadvantage: "low_income" }, display: "低收入戶" },
    ],
  },
  {
    id: "social_disadvantage",
    panelLabel: "社會弱勢",
    prompt: "是否具社會弱勢身分？（如身心障礙、原住民、特殊境遇家庭等）",
    kind: "choice",
    choices: yesNoChoices("social_disadvantage", "是", "否"),
  },
  {
    id: "household_size",
    panelLabel: "家庭人數",
    prompt: "你的家庭成員共幾人？（含本人）",
    kind: "number",
    placeholder: "例如 1",
    applyNumber: (value) => (form.household_size = value),
    panelValue: () => `${form.household_size} 人`,
  },
  {
    id: "monthly_income_total",
    panelLabel: "家庭月所得",
    prompt: "家庭每月總所得大約多少元？（全家合計）",
    // 算得出全家門檻時改問是/否，仍可直接輸入金額
    promptFn: () => {
      const total = incomeThresholdTotal();
      if (total == null) return "家庭每月總所得大約多少元？（全家合計）";
      return `全家每月總所得是否低於 ${total.toLocaleString()} 元？`;
    },
    kind: "number",
    placeholder: "例如 30000",
    applyNumber: (value) => {
      form.monthly_income_total = value;
      delete form.income_below_threshold; // 金額與自評擇一
    },
    panelValue: () =>
      form.monthly_income_total != null
        ? `${form.monthly_income_total.toLocaleString()} 元`
        : form.income_below_threshold
          ? "低於門檻（自評）"
          : "已達門檻（自評）",
  },
  {
    id: "owns_home",
    panelLabel: "自有住宅",
    prompt: "家庭成員是否有自有住宅？",
    kind: "choice",
    choices: yesNoChoices("owns_home", "有", "沒有"),
  },
  {
    id: "housing_legal",
    panelLabel: "房屋合法性",
    prompt: "租屋是否為合法住宅（有房屋稅籍、已保存登記或有合法證明）？",
    kind: "choice",
    choices: [
      { label: "是，合法住宅", set: { housing_legal: true }, display: "合法" },
      { label: "否 / 不確定（如頂加、違建）", set: { housing_legal: false }, display: "非合法/不確定" },
    ],
  },
  {
    id: "other_housing_subsidy",
    panelLabel: "其他住宅補助",
    prompt: "你目前是否正在領取其他政府住宅補助（社宅、包租代管等）？",
    kind: "choice",
    choices: yesNoChoices("other_housing_subsidy", "有", "沒有"),
  },
];

const PANEL_QUESTIONS = QUESTIONS.filter((q) => q.panelLabel);

let elChat: HTMLDivElement;
let elQuick: HTMLDivElement;
let elFreeText: HTMLInputElement;
let elSend: HTMLButtonElement;
let elPanel: HTMLDivElement;
let elCount: HTMLSpanElement;
let elSources: HTMLDivElement;
let elQProgress: HTMLDivElement;

// 問答串流進行中：鎖輸入避免重複送出
let chatBusy = false;

function setChatBusy(busy: boolean): void {
  chatBusy = busy;
  elFreeText.disabled = busy;
  elSend.disabled = busy;
  elSend.classList.toggle("opacity-50", busy);
  if (!busy) elFreeText.focus();
}

function createEl<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className = "",
  text = "",
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function createPill(label: string, onClick: () => void): HTMLButtonElement {
  const button = createEl(
    "button",
    "rounded-full border border-gray-300 bg-white px-4 py-2 text-sm text-gray-700 transition hover:border-brand hover:text-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200 dark:hover:border-brand-light dark:hover:text-brand-light dark:focus-visible:outline-brand-light",
    label,
  );
  button.onclick = onClick;
  return button;
}

function createSelect(
  className: string,
  placeholderText: string,
  options: string[],
  onPick: (value: string) => void,
): HTMLSelectElement {
  const select = createEl("select", className);
  const placeholder = createEl("option", "", placeholderText);
  placeholder.value = "";
  select.appendChild(placeholder);
  for (const name of options) {
    const option = createEl("option", "", name);
    option.value = name;
    select.appendChild(option);
  }
  select.onchange = () => {
    if (select.value) onPick(select.value);
  };
  return select;
}

function createLink(className: string, text: string, href: string): HTMLAnchorElement {
  const link = createEl("a", className, text);
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

let chatScrollPending = false;

function scrollChat(): void {
  // 需捲兩次：同步這次會停在當下高度，下一幀（版面/字型/換行定案後）才真正到底。
  // rAF 以旗標合併：串流每個 delta 都會呼叫，逐次排 rAF 會 layout thrashing。
  elChat.scrollTop = elChat.scrollHeight;
  if (chatScrollPending) return;
  chatScrollPending = true;
  requestAnimationFrame(() => {
    chatScrollPending = false;
    elChat.scrollTop = elChat.scrollHeight;
  });
}

function scrollChatTop(): void {
  // 進站開場用：rAF 同幀 FIFO，晚排程的本回呼必在 scrollChat 的捲底回呼之後執行
  elChat.scrollTop = 0;
  requestAnimationFrame(() => {
    elChat.scrollTop = 0;
  });
}

function appendBotBubble(text: string): HTMLDivElement {
  const bubble = createEl(
    "div",
    "bubble max-w-[85%] rounded-2xl rounded-tl-sm bg-brand-soft px-4 py-3 text-[15px] leading-relaxed text-gray-800 dark:bg-brand-soft-dark dark:text-gray-100",
    text,
  );
  elChat.appendChild(bubble);
  scrollChat();
  return bubble;
}

function appendThinkingBubble(label: string): { bubble: HTMLDivElement; setLabel: (t: string) => void } {
  const bubble = appendBotBubble("");
  const text = createEl("span", "", label);
  const dots = createEl("span", "thinking-dots ml-0.5", "");
  for (let i = 0; i < 3; i++) dots.appendChild(createEl("span", "", "·"));
  bubble.append(text, dots);
  return { bubble, setLabel: (t: string) => (text.textContent = t) };
}

function appendUserBubble(text: string): void {
  const wrapper = createEl("div", "flex justify-end");
  wrapper.appendChild(
    createEl(
      "div",
      "bubble max-w-[85%] rounded-2xl rounded-tr-sm bg-brand px-4 py-2.5 text-[15px] text-white",
      text,
    ),
  );
  elChat.appendChild(wrapper);
  scrollChat();
}

function renderPanel(): void {
  elPanel.replaceChildren();
  const visibleQuestions = PANEL_QUESTIONS.filter((q) => !q.when || q.when());
  if (qaMode && topicChosen) {
    const kept = visibleQuestions.filter((q) => displayValues[q.id] !== undefined).length;
    const bar = createEl(
      "div",
      "mb-2 flex items-center justify-between gap-2 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:bg-amber-900/30 dark:text-amber-300",
    );
    bar.appendChild(createEl("span", "", `租補試算進度已保留（${kept} / ${visibleQuestions.length} 題）`));
    const backButton = createEl(
      "button",
      "shrink-0 rounded-full bg-brand px-3 py-1 text-xs text-white transition hover:bg-brand-dark",
      "回到租補試算",
    );
    backButton.id = "resume-rent";
    backButton.onclick = () => {
      qaMode = false;
      chatTopic = "rent";
      appendUserBubble("回到租補試算");
      // 問卷已答完時 resumeQuestionnaire 什麼都不做（它靠 lastResultEl 擋掉重複發卡），
      // 按鈕於是變成死點擊。這裡是使用者明確要求回到試算，比照「重新試算」補一張最新結果。
      if (seekFirstUnanswered() >= QUESTIONS.length) {
        void submitEstimate();
        return;
      }
      resumeQuestionnaire();
    };
    bar.appendChild(backButton);
    elPanel.appendChild(bar);
  }
  let filledCount = 0;
  for (const question of visibleQuestions) {
    const isFilled = displayValues[question.id] !== undefined;
    if (isFilled) filledCount++;
    const isCurrent = currentQuestionId() === question.id;
    const row = createEl(
      "div",
      "flex items-center justify-between border-b border-gray-100 py-2.5 text-sm dark:border-gray-800",
    );
    row.appendChild(createEl("span", "text-gray-600 dark:text-gray-300", question.panelLabel!));

    const right = createEl("div", "flex items-center gap-2");
    right.appendChild(
      createEl(
        "span",
        isFilled
          ? "font-medium text-gray-900 dark:text-gray-100"
          : isCurrent
            ? "text-brand dark:text-brand-light"
            : "text-gray-300 dark:text-gray-600",
        isFilled ? displayValues[question.id] : isCurrent ? "詢問中…" : "尚未提供",
      ),
    );
    if (isFilled) {
      const editButton = createEl("button", "text-xs text-brand hover:underline dark:text-brand-light", "修改");
      editButton.onclick = () => editField(question.id);
      right.appendChild(editButton);
    } else {
      const addButton = createEl("button", "text-xs text-brand hover:underline dark:text-brand-light", "新增");
      addButton.onclick = () => openFieldModal(question);
      right.appendChild(addButton);
    }
    row.appendChild(right);
    elPanel.appendChild(row);
  }
  const complete = visibleQuestions.length > 0 && filledCount >= visibleQuestions.length;
  const rerunRow = createEl("div", "pt-3");
  const rerunButton = createEl(
    "button",
    "w-full rounded-xl bg-brand py-2 text-sm font-medium text-white transition hover:bg-brand-dark disabled:cursor-not-allowed disabled:bg-gray-200 disabled:text-gray-400 dark:disabled:bg-gray-800 dark:disabled:text-gray-600",
    "重新試算",
  );
  rerunButton.id = "rerun";
  rerunButton.disabled = !complete;
  if (!complete) rerunButton.title = "回答完所有題目後即可重新試算";
  rerunButton.onclick = () => {
    if (!complete) return;
    logFlow("面板重新試算");
    void submitEstimate();
  };
  rerunRow.appendChild(rerunButton);
  elPanel.appendChild(rerunRow);
  elCount.textContent = `${filledCount} / ${visibleQuestions.length} 項`;
  const percent = visibleQuestions.length ? Math.round((filledCount / visibleQuestions.length) * 100) : 0;
  elQProgress.style.width = `${percent}%`;
  const progressText = document.getElementById("qprogress-text");
  if (progressText) {
    progressText.textContent =
      filledCount === 0
        ? ""
        : filledCount >= visibleQuestions.length
          ? "資料齊全，為你估算"
          : `還差 ${visibleQuestions.length - filledCount} 題完成試算`;
  }
}

// 尚未回答人數題時的推定值：本人＋配偶＋子女
function defaultHouseholdSize(): number {
  return 1 + (form.married ? 1 : 0) + (form.num_children ?? 0);
}

// 全家門檻 = 每人門檻（附表一；新婚或有子女適用放寬的 3.5 倍那組）× 家庭人數
function incomeThresholdTotal(): number | null {
  if (!meta?.income_thresholds || !form.county) return null;
  const thresholds = meta.income_thresholds[form.county];
  if (!thresholds) return null;
  const relaxed = form.newlywed || (form.num_children ?? 0) > 0;
  const perPerson = relaxed ? thresholds.married_or_child : thresholds.normal;
  const size = form.household_size ?? defaultHouseholdSize();
  return perPerson * size;
}

function incomeChoices(): Choice[] | null {
  const total = incomeThresholdTotal();
  if (total == null) return null;
  const amount = total.toLocaleString();
  return [
    {
      label: `低於 ${amount} 元`,
      set: { income_below_threshold: true, monthly_income_total: null },
      display: "低於門檻（自評）",
    },
    {
      label: `${amount} 元以上`,
      set: { income_below_threshold: false, monthly_income_total: null },
      display: "已達門檻（自評）",
    },
  ];
}

function currentQuestion(): Question | null {
  // 選單階段與純問答主題沒有進行中的題目：打字走前置理解，不誤觸問卷作答
  if (!topicChosen || qaMode) return null;
  let index = questionIndex;
  while (index < QUESTIONS.length) {
    const question = QUESTIONS[index];
    if (!question.when || question.when()) {
      questionIndex = index;
      return question;
    }
    index++;
  }
  questionIndex = QUESTIONS.length;
  return null;
}

function currentQuestionId(): string | null {
  if (!topicChosen || qaMode) return null;
  const question = QUESTIONS[questionIndex];
  if (!question) return null;
  if (question.when && !question.when()) return null;
  return question.id;
}

// 回傳第一個「條件成立且尚未作答」的題目索引（全部答完回 QUESTIONS.length），
// 並一併把 questionIndex 移到該處。
function seekFirstUnanswered(): number {
  questionIndex = QUESTIONS.findIndex(
    (question) => (!question.when || question.when()) && !answeredIds.has(question.id),
  );
  if (questionIndex < 0) questionIndex = QUESTIONS.length;
  return questionIndex;
}

function goToNextUnanswered(): void {
  if (seekFirstUnanswered() < QUESTIONS.length) askNextQuestion();
  else void submitEstimate();
}

function proceed(): void {
  goToNextUnanswered();
}

function renderQuickControls(question: Question): void {
  if (question.kind === "choice") renderChoiceButtons(question);
  else if (question.kind === "county") renderCountyPicker();
  else if (question.kind === "district") renderDistrictPicker();
  else if (question.id === "monthly_income_total") {
    // 所得題：門檻算得出來才有是/否快選（打字輸入金額照常可用）
    renderChoiceButtons(question, incomeChoices() ?? []);
  }
  elQuick.appendChild(createTopicSwitchPill());
}

function presentQuestion(question: Question): void {
  elQuick.replaceChildren();
  appendBotBubble(promptText(question));
  configureInputBar(question);
  renderQuickControls(question);
  renderPanel();
}

function askNextQuestion(): void {
  const question = currentQuestion();
  if (!question) {
    void submitEstimate();
    return;
  }
  logFlow(`詢問 ${question.id}`);
  presentQuestion(question);
}

// 主題定義的單一資料來源（選單標題與編號由此衍生，增減主題只改這裡）。
// mode：questionnaire=進試算問卷；qa=純法規問答；soon=開發中
// corpusTopic：後端語料分包代號（決定問答用哪包語料與 cache 前綴）
// qaHint：qa 主題開場的示例問題；menuDetail：開場選單的補充說明
const TOPICS: {
  label: string;
  mode: "questionnaire" | "qa" | "soon";
  corpusTopic?: CorpusTopic;
  qaHint?: string;
  menuDetail?: string;
}[] = [
  {
    label: "300億租金補貼",
    mode: "questionnaire",
    corpusTopic: "rent",
  },
  {
    label: "長照十年計畫3.0",
    mode: "qa",
    corpusTopic: "ltc",
    qaHint: "例如：「長照3.0 什麼時候開始實施？」「長照3.0 有哪八大策略？」。",
  },
  {
    label: "職涯補助",
    mode: "qa",
    corpusTopic: "career",
    qaHint:
      "例如：「產業新尖兵計畫補助多少訓練費？」「失業給付可以領幾個月、每月領多少？」。",
  }
];

let topicChosen = false;
let qaMode = false; // 純問答主題：不進問卷，插話回覆後只重掛選項
// 問答語料主題（後端按主題分包、各自獨立 context cache）；選單階段與租補問卷都用 rent
let chatTopic: CorpusTopic = "rent";
// 思考模式：回答前先深入推理，更準但較慢、耗更多 tokens
let thinkingMode = localStorage.getItem("thinking") === "1";

function renderTopicPills(): void {
  elQuick.replaceChildren();
  for (const topic of TOPICS) {
    const label =
      topic.mode === "questionnaire" && topicChosen ? `${topic.label}（繼續試算）` : topic.label;
    elQuick.appendChild(
      createPill(label, () => {
        appendUserBubble(label);
        logFlow(`選擇主題 ${topic.label}`);
        if (topic.mode === "questionnaire") {
          const returning = topicChosen && qaMode;
          topicChosen = true;
          qaMode = false;
          chatTopic = topic.corpusTopic ?? "rent";
          if (returning) {
            resumeQuestionnaire(); // 重問中斷的那一題
          } else {
            proceed(); // 跳到第一個未回答的題目：選單階段已自動填過的欄位不重問
          }
        } else if (topic.mode === "qa") {
          qaMode = true;
          chatTopic = topic.corpusTopic ?? "rent";
          appendBotBubble(
            `好的！你可以直接輸入「${topic.label}」的問題，我會依官方文件與法規回答並附原文引用。` +
              (topic.qaHint ?? "") +
              "試算功能開發中。" +
              (topicChosen ? "你的租補試算進度已保留，右欄可隨時回去繼續。" : ""),
          );
          renderTopicPills();
          renderPanel(); // 讓右欄長出「進度已保留」提示條
        } else {
          appendBotBubble(
            `「${topic.label}」功能開發中，敬請期待！目前可先查詢「300億租金補貼」。`,
          );
          renderTopicPills();
        }
      }),
    );
  }
}

const TOPIC_MENU_TEXT =
  "請選擇你想了解的補助項目：\n" +
  TOPICS.map((t, i) => `${i + 1}. ${t.label}${t.menuDetail ?? ""}`).join("\n");

function presentTopicMenu(): void {
  const bubble = appendBotBubble(TOPIC_MENU_TEXT);
  bubble.classList.add("whitespace-pre-wrap"); // 保留 menuDetail 子項目的縮排空格
  renderTopicPills();
}

function presentTopicSwitchMenu(): void {
  appendBotBubble(
    topicChosen ? "要切換到哪個主題？你的租補試算進度會保留。" : "要切換到哪個主題？",
  );
  renderTopicPills();
}

// 常駐切換入口，掛在每題選項列與結果畫面尾端
function createTopicSwitchPill(): HTMLButtonElement {
  const button = createEl(
    "button",
    "rounded-full border border-dashed border-gray-300 px-4 py-2 text-sm text-gray-400 transition hover:border-brand hover:text-brand dark:border-gray-600 dark:text-gray-500 dark:hover:border-brand-light dark:hover:text-brand-light",
    "⇄ 切換主題",
  );
  button.onclick = () => presentTopicSwitchMenu();
  return button;
}

function commitChoice(question: Question, choice: Choice, echo = true): void {
  Object.assign(form, choice.set);
  if (question.panelLabel) displayValues[question.id] = choice.display;
  answeredIds.add(question.id);
  logFlow(`回答 ${question.id} =`, choice.set);
  if (echo) appendUserBubble(choice.label);
  proceed();
}

function commitSelection(questionId: string, value: string, echo = true): void {
  (form as Record<string, unknown>)[questionId] = value;
  displayValues[questionId] = value;
  answeredIds.add(questionId);
  if (questionId === "county") resetDistrict();
  logFlow(`回答 ${questionId} = ${value}`);
  if (echo) appendUserBubble(value);
  proceed();
}

function commitNumber(question: Question, value: number, echo = true): void {
  question.applyNumber!(value);
  displayValues[question.id] = question.panelValue!();
  answeredIds.add(question.id);
  logFlow(`回答 ${question.id} = ${value}`);
  if (echo) appendUserBubble(String(value));
  proceed();
}

function resetDistrict(): void {
  delete form.district;
  delete displayValues.district;
  answeredIds.delete("district");
}

function editField(questionId: string): void {
  const index = QUESTIONS.findIndex((q) => q.id === questionId);
  if (index < 0) return;
  if (lastResultEl) {
    lastResultEl.remove();
    lastResultEl = null;
  }
  // 必須先離開 qaMode，否則 currentQuestion 會回 null 而誤觸 submitEstimate
  if (qaMode) {
    qaMode = false;
    chatTopic = "rent";
  }
  questionIndex = index;
  logFlow(`修改 ${questionId}`);
  askNextQuestion();
}

// 「新增」彈窗：未填項目由右欄直接補資料，不打斷問卷
let fieldModalEl: HTMLDivElement | null = null;

function closeFieldModal(): void {
  if (!fieldModalEl) return;
  fieldModalEl.remove();
  fieldModalEl = null;
  elFreeText.focus(); // 焦點還給輸入框，鍵盤流程不中斷
}

function openFieldModal(question: Question): void {
  closeFieldModal();
  const overlay = createEl("div", "fixed inset-0 z-50 grid place-items-center bg-black/40 p-4");
  overlay.id = "field-modal";
  overlay.onclick = (event) => {
    if (event.target === overlay) closeFieldModal();
  };
  const box = createEl("div", "w-full max-w-md rounded-2xl border border-gray-200 bg-white p-5 shadow-xl dark:border-gray-700 dark:bg-gray-900");
  box.appendChild(createEl("div", "mb-1 text-sm text-gray-500 dark:text-gray-400", `新增「${question.panelLabel}」`));
  box.appendChild(createEl("div", "mb-4 font-medium text-gray-900 dark:text-gray-100", promptText(question)));

  // 只有「新增的正是目前詢問中的題目」才推進問卷，其餘不打斷。
  // display 省略時於 apply 後才取面板顯示值：數字題的 panelValue 需先套用才有效。
  const save = (apply: () => void, display?: string) => {
    const wasCurrent = currentQuestion()?.id === question.id;
    apply();
    const shown = display ?? displayValues[question.id] ?? "";
    closeFieldModal();
    logFlow(`面板新增 ${question.id} = ${shown}`);
    if (wasCurrent) {
      appendBotBubble(`已從右側面板新增：${question.panelLabel} ${shown}。`);
      proceed();
    } else {
      renderPanel();
    }
  };

  const body = createEl("div", "flex flex-wrap items-center gap-2");
  const addChoicePills = (choices: Choice[]) => {
    for (const choice of choices) {
      body.appendChild(
        createPill(choice.label, () =>
          save(() => {
            Object.assign(form, choice.set);
            markAnswered(question.id, choice.display);
          }, choice.display),
        ),
      );
    }
  };
  if (question.kind === "choice") {
    addChoicePills(question.choices!);
  } else if (question.kind === "county" || question.kind === "district") {
    const isCounty = question.kind === "county";
    const options = isCounty
      ? meta!.counties
      : (meta!.district_counties[form.county as string] ?? []);
    body.appendChild(
      createSelect(
        "w-full rounded-xl border border-gray-300 bg-white px-4 py-2.5 text-sm text-gray-700 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200",
        isCounty ? "請選擇縣市…" : "請選擇行政區…",
        options,
        (value) =>
          save(() => {
            if (isCounty) resetDistrict();
            (form as Record<string, unknown>)[question.id] = value;
            markAnswered(question.id, value);
          }, value),
      ),
    );
  } else {
    // 所得題：是/否快選（門檻算得出來才有）；下方數字輸入照常可用
    if (question.id === "monthly_income_total") addChoicePills(incomeChoices() ?? []);
    const input = createEl("input", "flex-1 rounded-xl border border-gray-300 px-4 py-2.5 text-sm outline-none focus:border-brand dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100");
    input.type = "text";
    input.placeholder = question.placeholder ?? "請輸入數字";
    const hint = createEl("div", "hidden w-full text-xs text-red-600", "請輸入有效的數字");
    const submit = () => {
      const value = parseNumber(input.value.trim());
      if (value === null) {
        hint.classList.remove("hidden");
        return;
      }
      save(() => {
        question.applyNumber!(value);
        markAnswered(question.id, question.panelValue!());
      });
    };
    input.onkeydown = (event) => {
      // isComposing：擋掉注音/拼音選字時的 Enter
      if (event.key === "Enter" && !event.isComposing) submit();
    };
    const confirmButton = createEl(
      "button",
      "rounded-full bg-brand px-5 py-2 text-sm text-white transition hover:bg-brand-dark",
      "確定",
    );
    confirmButton.onclick = submit;
    body.append(input, confirmButton, hint);
    window.setTimeout(() => input.focus(), 0);
  }
  box.appendChild(body);

  const foot = createEl("div", "mt-4 text-right");
  const cancelButton = createEl("button", "text-sm text-gray-400 hover:text-gray-600 dark:hover:text-gray-300", "取消");
  cancelButton.onclick = closeFieldModal;
  foot.appendChild(cancelButton);
  box.appendChild(foot);

  overlay.appendChild(box);
  document.body.appendChild(overlay);
  fieldModalEl = overlay;
}

function renderChoiceButtons(question: Question, choices = question.choices!): void {
  for (const choice of choices) {
    elQuick.appendChild(createPill(choice.label, () => commitChoice(question, choice)));
  }
}

const QUICK_SELECT_CLASS =
  "rounded-full border border-gray-300 bg-white px-4 py-2 text-sm text-gray-700 dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200";

function renderCountyPicker(): void {
  for (const name of ["臺北市", "新北市", "桃園市"]) {
    elQuick.appendChild(createPill(name, () => commitSelection("county", name)));
  }
  elQuick.appendChild(
    createSelect(QUICK_SELECT_CLASS, "其他縣市…", meta!.counties, (value) =>
      commitSelection("county", value),
    ),
  );
}

function renderDistrictPicker(): void {
  const districts = meta!.district_counties[form.county as string] ?? [];
  elQuick.appendChild(
    createSelect(QUICK_SELECT_CLASS, "請選擇行政區…", districts, (value) =>
      commitSelection("district", value),
    ),
  );
}

function configureInputBar(question: Question): void {
  // 一律 text：type=number 會擋中文，數字題也要能打字插話問問題
  elFreeText.type = "text";
  elFreeText.value = "";
  if (question.kind === "number") {
    elFreeText.placeholder = `${question.placeholder ?? "請輸入數字"}（也可以打字問我問題）`;
    if (question.id === "household_size") {
      elFreeText.value = String(defaultHouseholdSize());
    }
  } else {
    elFreeText.placeholder = "點上方選項回答，或隨時打字問我問題…";
  }
  elFreeText.focus();
}

function matchChoice(question: Question, text: string): Choice | null {
  const choices = question.choices ?? [];
  const exact = choices.find((c) => c.label === text || c.display === text);
  if (exact) return exact;
  const partial = choices.filter((c) => c.label.includes(text) || text.includes(c.display));
  return partial.length === 1 ? partial[0] : null;
}

function normalizeCountyText(text: string): string {
  return text.replace(/台/g, "臺");
}

// 先全等、再雙向包含（「北市」→臺北市、「臺北市中正區」→臺北市）
function fuzzyFind(list: string[], text: string): string | null {
  return (
    list.find((item) => item === text) ??
    list.find((item) => item.includes(text) || text.includes(item)) ??
    null
  );
}

function resolveCounty(text: string): string | null {
  return fuzzyFind(meta!.counties, normalizeCountyText(text));
}

function resolveDistrict(text: string): string | null {
  return fuzzyFind(meta!.district_counties[form.county as string] ?? [], text);
}

function parseNumber(text: string): number | null {
  if (text === "") return null;
  const value = Number(text.replace(/,/g, ""));
  return Number.isNaN(value) || value < 0 ? null : value;
}

// 把輸入解析成「目前題目的答案」但不提交：回傳預覽文字與提交動作，交由呼叫端定奪
function resolvePendingAnswer(
  question: Question,
  raw: string,
): { preview: string; commit: () => void } | null {
  if (question.kind === "number") {
    const value = parseNumber(raw);
    if (value === null) return null;
    // 借 panelValue 產生帶單位的預覽（如「30 歲」）：暫套用後必須還原，不得留副作用
    const snapshot = { ...form };
    question.applyNumber!(value);
    const preview = question.panelValue!();
    for (const key of Object.keys(form)) delete (form as Record<string, unknown>)[key];
    Object.assign(form, snapshot);
    return { preview, commit: () => commitNumber(question, value, false) };
  }
  if (question.kind === "county") {
    const matched = resolveCounty(raw);
    if (!matched) return null;
    return { preview: matched, commit: () => commitSelection("county", matched, false) };
  }
  if (question.kind === "district") {
    const matched = resolveDistrict(raw);
    if (!matched) return null;
    return { preview: matched, commit: () => commitSelection("district", matched, false) };
  }
  const choice = matchChoice(question, raw);
  if (!choice) return null;
  return { preview: choice.display, commit: () => commitChoice(question, choice, false) };
}

// 擷取欄位的確認流程：單筆直接問，多筆列成清單一次確認
function presentFillsConfirmation(fills: Extracted[]): void {
  const summary =
    fills.length === 1
      ? fills[0].summary
      : fills.map((f) => `${f.label} ${f.summary}`).join("、");
  appendBotBubble(`您要填入${summary}作為已了解資訊嗎？`);
  elQuick.replaceChildren(
    createPill("是", () => {
      appendUserBubble("是");
      for (const fill of fills) fill.apply();
      renderPanel();
      logFlow("確認填入", fills.map((f) => f.id));
      resumeQuestionnaire();
    }),
    createPill("否", () => {
      appendUserBubble("否");
      appendBotBubble("好的，這筆不填入。");
      resumeQuestionnaire();
    }),
  );
  scrollChat();
}

// 自由輸入的欄位擷取：一句話常帶多個資訊（如「台北市 單身 28歲」）。只收
// 「尚未回答」且「句意明確」的欄位；模稜兩可（如僅說「已婚」分不出是否新婚）留給問卷。
interface Extracted {
  id: string;
  label: string;
  summary: string;
  apply: () => void;
}

function markAnswered(id: string, display: string): void {
  displayValues[id] = display;
  answeredIds.add(id);
}

// 每個可自動填入的欄位「怎麼寫進 form、怎麼顯示」的單一定義。兩條擷取路徑
//（extractFromFreeText 的 regex 掃描、collectLlmFills 的前置理解）只負責解析出值，
// 寫入與顯示一律走這裡，否則面板顯示會與 form 內容不一致。
interface FillSpec<T> {
  label: string;
  describe: (value: T) => string;
  set: (value: T) => void;
}

const FILL_SPECS = {
  county: {
    label: "租屋縣市",
    describe: (v) => v,
    set: (v) => {
      resetDistrict(); // 換縣市必須清掉舊行政區，否則留下不屬於該縣市的區
      form.county = v;
    },
  } as FillSpec<string>,
  district: {
    label: "行政區",
    describe: (v) => v,
    set: (v) => void (form.district = v),
  } as FillSpec<string>,
  age: {
    label: "年齡",
    describe: (v) => `${v} 歲`,
    set: (v) => void (form.age = v),
  } as FillSpec<number>,
  // 只收「未婚」：已婚還需分新婚與登記時點（影響加碼倍數），留給問卷精準詢問
  marital: {
    label: "婚姻狀態",
    describe: () => "未婚",
    set: () => {
      form.married = false;
      form.newlywed = false;
      form.marriage_after_115 = false;
    },
  } as FillSpec<false>,
  num_children: {
    label: "未成年子女",
    describe: (v) => `${v} 名`,
    set: (v) => void (form.num_children = v),
  } as FillSpec<number>,
  disadvantage: {
    label: "經濟弱勢身分",
    describe: (v) => (v === "none" ? "無" : v === "mid_low_income" ? "中低收入戶" : "低收入戶"),
    set: (v) => void (form.disadvantage = v),
  } as FillSpec<"none" | "mid_low_income" | "low_income">,
  social_disadvantage: {
    label: "社會弱勢",
    describe: (v) => (v ? "是" : "否"),
    set: (v) => void (form.social_disadvantage = v),
  } as FillSpec<boolean>,
  household_size: {
    label: "家庭人數",
    describe: (v) => `${v} 人`,
    set: (v) => void (form.household_size = v),
  } as FillSpec<number>,
  monthly_income_total: {
    label: "家庭月所得",
    describe: (v) => `${v.toLocaleString()} 元`,
    set: (v) => {
      form.monthly_income_total = v;
      delete form.income_below_threshold; // 金額與自評擇一
    },
  } as FillSpec<number>,
  owns_home: {
    label: "自有住宅",
    describe: (v) => (v ? "有" : "沒有"),
    set: (v) => void (form.owns_home = v),
  } as FillSpec<boolean>,
  housing_legal: {
    label: "房屋合法性",
    describe: (v) => (v ? "合法" : "非合法/不確定"),
    set: (v) => void (form.housing_legal = v),
  } as FillSpec<boolean>,
};

type FillId = keyof typeof FILL_SPECS;
type FillValue<K extends FillId> = (typeof FILL_SPECS)[K] extends FillSpec<infer T> ? T : never;

// 包成待確認的擷取結果：一律先經使用者確認才 apply
function fill<K extends FillId>(id: K, value: FillValue<K>): Extracted {
  const spec = FILL_SPECS[id] as FillSpec<FillValue<K>>;
  const summary = spec.describe(value);
  return {
    id,
    label: spec.label,
    summary,
    apply: () => {
      spec.set(value);
      markAnswered(id, summary);
    },
  };
}

function extractFromFreeText(raw: string): Extracted[] {
  const text = normalizeCountyText(raw);
  // 問句且無第一人稱＝在詢問制度（如「有65歲以上的租金補貼嗎?」），
  // 句中的數字/身分是問題主題而非自述，一律不擷取。
  if (looksLikeQuestion(text) && !/我|本人/.test(text)) return [];
  const out: Extracted[] = [];
  const pending = (id: string) => !answeredIds.has(id);

  // 縣市：全名優先，再比對去掉「縣/市」的簡稱；有歧義（新竹、嘉義）就不填
  let county = form.county as string | undefined;
  if (pending("county") && meta) {
    let hits = meta.counties.filter((c) => text.includes(c));
    if (!hits.length) {
      hits = meta.counties.filter((c) => text.includes(c.slice(0, c.length - 1)));
    }
    if (hits.length === 1) {
      const hit = hits[0];
      county = hit;
      out.push(fill("county", hit));
    }
  }
  // 行政區：需縣市已知（已填或本句剛擷取到）
  if (meta && county && (pending("district") || out.some((e) => e.id === "county"))) {
    const district = (meta.district_counties[county] ?? []).find((d) => text.includes(d));
    if (district) {
      out.push(fill("district", district));
    }
  }
  // 年齡：排除範圍語境，「65歲以上」「年滿20歲」是制度描述而非本人年齡
  if (pending("age")) {
    const m = text.match(/(\d{1,2})\s*歲/);
    if (m) {
      const idx = m.index!;
      const after = text.slice(idx + m[0].length);
      const before = text.slice(Math.max(0, idx - 2), idx);
      const isRange = /^[以之]?[上下內]/.test(after) || /年?滿$|未滿$/.test(before);
      if (!isRange) {
        out.push(fill("age", Number(m[1])));
      }
    }
  }
  // 只填無歧義的「未婚/單身」；「已婚/新婚」需再分登記時點，留給問卷
  if (pending("marital") && /未婚|單身/.test(text) && !/已婚|新婚/.test(text)) {
    out.push(fill("marital", false));
  }
  if (pending("num_children")) {
    const none = /(?:沒有|無)\s*(?:未成年)?(?:子女|小孩|孩子|兒女)/.test(text);
    const m = text.match(/(\d+)\s*(?:個|名|位)\s*(?:未成年)?(?:子女|小孩|孩子|兒女)/);
    const n = none ? 0 : m ? Number(m[1]) : null;
    if (n !== null) {
      out.push(fill("num_children", n));
    }
  }
  // 「中低收」是「低收」的超字串，必須先比對，順序不可調換
  if (pending("disadvantage")) {
    if (/(?:不是|非|沒有|無)中?低收/.test(text)) {
      out.push(fill("disadvantage", "none"));
    } else if (/中低收入?戶?/.test(text)) {
      out.push(fill("disadvantage", "mid_low_income"));
    } else if (/低收入?戶?/.test(text)) {
      out.push(fill("disadvantage", "low_income"));
    }
  }
  if (pending("social_disadvantage") && /身心障礙|身障|原住民|特殊境遇/.test(text)) {
    out.push(fill("social_disadvantage", true));
  }
  // 家庭人數：需有「全家/家庭…X人」語境，避免誤抓其他數字
  if (pending("household_size")) {
    const m = text.match(/(?:全家|家庭|一家|家裡)\s*(?:共|有)?\s*(\d+)\s*[人口]/);
    if (m) {
      out.push(fill("household_size", Number(m[1])));
    }
  }
  // 家庭月所得：需有「收入/所得/薪」字眼，避免把租金等數字當所得
  if (pending("monthly_income_total")) {
    const m = text.match(/(?:月收入|月所得|月薪|收入|所得|薪水|薪資)\s*(?:約|大約|大概)?\s*([\d,]+(?:\.\d+)?)\s*(萬)?/);
    if (m) {
      let value = Number(m[1].replace(/,/g, ""));
      if (m[2]) value *= 10000;
      if (value > 0) {
        out.push(fill("monthly_income_total", value));
      }
    }
  }
  if (pending("owns_home")) {
    if (/(?:名下|家人|家庭成員)?\s*(?:沒有|無)\s*(?:自有)?(?:住宅|房產|房子|自宅|不動產)/.test(text)) {
      out.push(fill("owns_home", false));
    } else if (/名下有(?:房|住宅|自宅)|有自有住宅/.test(text)) {
      out.push(fill("owns_home", true));
    }
  }
  // 房屋合法性：僅明確提到頂加/違建時填「非合法」
  if (pending("housing_legal") && /頂樓加蓋|頂加|違建/.test(text)) {
    out.push(fill("housing_legal", false));
  }
  return out;
}

function looksLikeQuestion(text: string): boolean {
  return /[?？]/.test(text) || /嗎|如何|怎麼|什麼|哪些|多少/.test(text);
}

// 引用來源：行內標記 + 懸停彈窗 + 左欄原文
let popupEl: HTMLDivElement | null = null;
let hidePopupTimer: number | undefined;
let lastChatQuery = ""; // 產生本批引用的提問，用於在原文中定位關鍵字

const HIGHLIGHT_CLASS = "rounded-sm bg-amber-200 px-0.5 text-gray-900 dark:bg-amber-400/30 dark:text-amber-100";

// 純虛詞/問句詞/方位功能詞不標記
const STOP_TOKENS = new Set([
  "可以", "最多", "多少", "什麼", "怎麼", "如何", "請問", "是否", "有沒有", "需要", "應該", "還是",
  "以上", "以下", "以內", "未滿", "超過", "規定", "其中", "之一", "依據", "相關", "其他", "如下", "以及", "例如",
]);
const STOP_CHARS = "的是在有了嗎呢我你他她它們與及或都很也就還這那哪些個為嘛啊喔欸要會、，。？！?!,.　 ";

function countOccurrences(text: string, keyword: string): number {
  let count = 0;
  let i = 0;
  while ((i = text.indexOf(keyword, i)) >= 0) {
    count++;
    i += keyword.length;
  }
  return count;
}

function isStopKeyword(s: string): boolean {
  return STOP_TOKENS.has(s) || [...s].every((ch) => STOP_CHARS.includes(ch));
}

// 以停用詞/虛字把提問切成語意片段，關鍵字比對不得跨片段：整句比對時停用詞尾字
// 會與後字黏成跨詞邊界的垃圾串（「可以申請」滑成匹配「以申請人」的「以申請」）。
function querySegments(query: string): string[] {
  let q = query;
  for (const t of [...STOP_TOKENS].sort((a, b) => b.length - a.length)) {
    q = q.split(t).join("\x00");
  }
  const segments: string[] = [];
  let current = "";
  for (const ch of q) {
    if (ch === "\x00" || STOP_CHARS.includes(ch)) {
      if (current) segments.push(current);
      current = "";
    } else {
      current += ch;
    }
  }
  if (current) segments.push(current);
  return segments;
}

// 找出「提問與該段原文共有」的關鍵字：逐位置貪婪延伸出原文中的最長子字串（≥2 字），
// 濾掉虛詞後由長到短排序（比對時長詞優先）。
// 頻率上限：出現 >3 次者是該段主題詞（如「租金補貼」），整片標黃失去定位意義故不標；
// 全被濾掉時保留最長者。
function extractKeywords(query: string, text: string): string[] {
  const found = new Set<string>();
  for (const segment of querySegments(query)) {
    let i = 0;
    while (i < segment.length) {
      let len = 0;
      while (i + len < segment.length && text.includes(segment.slice(i, i + len + 1))) len++;
      if (len >= 2) {
        const keyword = segment.slice(i, i + len);
        if (!isStopKeyword(keyword)) found.add(keyword);
        i += len;
      } else {
        i++;
      }
    }
  }
  const all = [...found].sort((a, b) => b.length - a.length);
  const informative = all.filter((k) => countOccurrences(text, k) <= 3);
  return informative.length ? informative : all.slice(0, 1);
}

function renderHighlighted(text: string, keywords: string[]): DocumentFragment {
  const frag = document.createDocumentFragment();
  if (!keywords.length) {
    frag.append(text);
    return frag;
  }
  let i = 0;
  let plainStart = 0;
  while (i < text.length) {
    const keyword = keywords.find((k) => text.startsWith(k, i));
    if (keyword) {
      if (i > plainStart) frag.append(text.slice(plainStart, i));
      frag.append(createEl("mark", HIGHLIGHT_CLASS, keyword));
      i += keyword.length;
      plainStart = i;
    } else {
      i++;
    }
  }
  if (plainStart < text.length) frag.append(text.slice(plainStart));
  return frag;
}

// 優先整句標亮模型抄錄、後端逐字驗證過的引句；無引句或比對不到才退回關鍵字啟發式
function renderCitationBody(c: Citation): DocumentFragment {
  if (c.quote) {
    const at = c.text.indexOf(c.quote);
    if (at >= 0) {
      const frag = document.createDocumentFragment();
      if (at > 0) frag.append(c.text.slice(0, at));
      frag.append(createEl("mark", HIGHLIGHT_CLASS, c.quote));
      frag.append(c.text.slice(at + c.quote.length));
      return frag;
    }
  }
  return renderHighlighted(c.text, extractKeywords(lastChatQuery, c.text));
}

// relative 不可拿掉：mark.offsetTop 需以此容器為基準才能捲到關鍵字那一行
function createCitationBody(c: Citation, maxHeightClass: string): HTMLDivElement {
  const body = createEl(
    "div",
    `relative ${maxHeightClass} overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-gray-600 dark:text-gray-300`,
  );
  body.appendChild(renderCitationBody(c));
  return body;
}

// 捲到最長（最具體）關鍵字的第一次出現處；容器需為 relative 定位
function scrollToFirstMark(container: HTMLElement): void {
  const marks = [...container.querySelectorAll("mark")] as HTMLElement[];
  if (!marks.length) return;
  const maxLen = Math.max(...marks.map((m) => m.textContent?.length ?? 0));
  const target = marks.find((m) => (m.textContent?.length ?? 0) === maxLen)!;
  container.scrollTop = Math.max(0, target.offsetTop - container.clientHeight / 2);
}

function renderSourcesEmpty(): void {
  elSources.replaceChildren(
    createEl("div", "text-sm text-gray-400 dark:text-gray-500", "這裡會顯示引用的法規原文。"),
  );
}

function renderSourcesPanel(citations: Citation[]): void {
  elSources.replaceChildren();
  for (const c of citations) {
    const card = createEl("div", "rounded-xl border border-gray-100 bg-gray-50 p-3 transition dark:border-gray-800 dark:bg-gray-800/60");
    card.id = `source-${c.n}`;
    const head = createEl("div", "mb-1 flex items-center gap-2");
    head.appendChild(
      createEl("span", "grid h-5 w-5 shrink-0 place-items-center rounded-full bg-brand text-xs font-bold text-white", String(c.n)),
    );
    head.appendChild(createEl("span", "text-sm font-medium text-gray-800 dark:text-gray-100", `${c.law_name} ${c.ref}`));
    card.appendChild(head);
    const body = createCitationBody(c, "max-h-40");
    card.appendChild(body);
    const foot = createEl("div", "mt-1.5 flex items-center justify-between");
    foot.appendChild(createEl("span", "text-[11px] text-gray-400 dark:text-gray-500", c.revised));
    foot.appendChild(
      createLink("text-xs text-brand underline dark:text-brand-light", "官方來源", c.url),
    );
    card.appendChild(foot);
    elSources.appendChild(card);
    scrollToFirstMark(body); // 需已掛進 DOM 才有版面資訊
  }
}

function getPopup(): HTMLDivElement {
  if (!popupEl) {
    popupEl = createEl("div", "citation-popup hidden");
    popupEl.onmouseenter = () => window.clearTimeout(hidePopupTimer);
    popupEl.onmouseleave = () => scheduleHidePopup();
    document.body.appendChild(popupEl);
  }
  return popupEl;
}

function showCitationPopup(anchor: HTMLElement, c: Citation): void {
  window.clearTimeout(hidePopupTimer);
  const popup = getPopup();
  popup.replaceChildren();
  popup.appendChild(createEl("div", "mb-1 text-sm font-medium text-gray-800 dark:text-gray-100", `${c.law_name} ${c.ref}`));
  // 不截斷原文：會切掉關鍵段落，且容器本身可捲動
  const body = createCitationBody(c, "max-h-48");
  popup.appendChild(body);
  popup.appendChild(
    createLink(
      "mt-2 inline-block text-xs text-brand underline dark:text-brand-light",
      "查看官方來源",
      c.url,
    ),
  );
  popup.classList.remove("hidden");

  const rect = anchor.getBoundingClientRect();
  const width = 320;
  const maxLeft = window.scrollX + document.documentElement.clientWidth - width - 12;
  popup.style.left = `${Math.max(12, Math.min(rect.left + window.scrollX, maxLeft))}px`;
  popup.style.top = `${rect.bottom + window.scrollY + 6}px`;
  scrollToFirstMark(body); // 顯示定位後才有版面資訊
}

function scheduleHidePopup(): void {
  hidePopupTimer = window.setTimeout(() => getPopup().classList.add("hidden"), 180);
}

function highlightSource(n: number): void {
  const card = document.getElementById(`source-${n}`);
  if (!card) return;
  card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  card.classList.add("ring-2", "ring-brand");
  window.setTimeout(() => card.classList.remove("ring-2", "ring-brand"), 1200);
}

function createCitationChip(c: Citation): HTMLElement {
  const chip = createEl("span", "citation-chip", String(c.n));
  chip.tabIndex = 0;
  chip.onmouseenter = () => showCitationPopup(chip, c);
  chip.onmouseleave = () => scheduleHidePopup();
  chip.onfocus = () => showCitationPopup(chip, c);
  chip.onclick = () => highlightSource(c.n);
  return chip;
}

// 行文中的引用標記（[3]／【來源 3】；全語料模式編號可達三位數）。
// 必須每次產生新實例：帶 g 旗標的 regex 有 lastIndex 狀態，共用會互相干擾。
const citationMarker = (): RegExp => /[\[【]\s*(?:來源\s*)?(\d{1,3})\s*[\]】]/g;

// 極簡 markdown 渲染：只支援「### 標題」「- 條列」「**粗體**」「| 表格 |」四種語法
//（與後端生成規則對齊），其餘照純文字；行內同時把 [n]／【n】標記轉成引用 chip。
// 全程用 DOM API 建節點、不經 innerHTML。回傳是否有轉出行內 chip。
function renderMarkdown(el: HTMLElement, answer: string, byN: Map<number, Citation>): boolean {
  // 提示詞已禁止，但模型仍偶爾給規則查詢結果自創「[規則查詢結果]」「[RULES]」
  // 這類非數字方括號標註；chip 只認數字編號，這些一律濾掉不顯示
  answer = answer.replace(/\s*[\[【](?:RULES|規則[^\]】]{0,8})[\]】]/g, "");
  el.replaceChildren();
  let inlined = false;
  const inline = (parent: HTMLElement, text: string) => {
    // split 捕獲組：偶數索引為一般文字、奇數索引為引用編號
    const parts = text.split(citationMarker());
    for (let i = 0; i < parts.length; i++) {
      if (i % 2 === 1) {
        const c = byN.get(Number(parts[i]));
        if (c) {
          parent.append(createCitationChip(c));
          inlined = true;
        } else {
          parent.append(document.createTextNode(`[${parts[i]}]`));
        }
        continue;
      }
      const bold = parts[i].split(/\*\*([^*]+)\*\*/g);
      for (let j = 0; j < bold.length; j++) {
        if (!bold[j]) continue;
        if (j % 2 === 1) parent.append(createEl("strong", "font-semibold", bold[j]));
        else parent.append(document.createTextNode(bold[j]));
      }
    }
  };
  let list: HTMLUListElement | null = null;
  let table: HTMLTableElement | null = null;
  for (const line of answer.split("\n")) {
    const row = /^\s*\|(.+)\|\s*$/.exec(line);
    if (row) {
      list = null;
      const cells = row[1].split("|").map((s) => s.trim());
      if (cells.every((c) => /^:?-{2,}:?$/.test(c))) continue; // 表頭下的分隔線
      const head = !table;
      if (!table) {
        const wrap = createEl("div", "overflow-x-auto my-1");
        wrap.append((table = createEl("table", "border-collapse text-sm")));
        el.append(wrap);
      }
      const tr = createEl("tr");
      for (const c of cells) {
        const cell = createEl(
          head ? "th" : "td",
          "border border-gray-300 px-2 py-1 text-left align-top dark:border-gray-500" +
            (head ? " font-semibold" : ""),
        );
        inline(cell, c);
        tr.append(cell);
      }
      table.append(tr);
      continue;
    }
    table = null;
    const item = /^\s*[-*]\s+(.*)/.exec(line);
    if (item) {
      if (!list) el.append((list = createEl("ul", "list-disc pl-5 my-1 space-y-0.5")));
      const li = createEl("li");
      inline(li, item[1]);
      list.append(li);
      continue;
    }
    list = null;
    if (!line.trim()) {
      el.append(createEl("div", "h-2")); // 空行＝段落間距（行都拆成 div 後 \n 已失效）
      continue;
    }
    const heading = /^\s*#{1,6}\s+(.*)/.exec(line);
    const block = createEl("div", heading ? "font-bold mt-2" : "");
    inline(block, heading ? heading[1] : line);
    el.append(block);
  }
  return inlined;
}

// 渲染回答（markdown＋行內 chip）。無 [n] 標記時：chipFallback=true（模板回覆）
// 把全部 chip 接在句尾；false（LLM 婉拒／查無依據）不掛不相干的 chip。
function appendBotAnswer(answer: string, citations: Citation[], chipFallback = true): void {
  const bubble = createEl(
    "div",
    "bubble max-w-[90%] rounded-2xl rounded-tl-sm bg-brand-soft px-4 py-3 text-[15px] leading-relaxed text-gray-800 whitespace-pre-wrap dark:bg-brand-soft-dark dark:text-gray-100",
  );
  const byN = new Map(citations.map((c) => [c.n, c]));
  const inlined = renderMarkdown(bubble, answer, byN);
  if (!inlined && chipFallback) {
    for (const c of citations) {
      bubble.append(document.createTextNode(" "), createCitationChip(c));
    }
  }
  elChat.appendChild(bubble);
  scrollChat();
}

// 收集前置理解抽出的欄位（不直接套用，僅收未回答者）。
// LLM 輸出不受信任，必須逐欄驗證型別與範圍；通過後的寫入與顯示一律走 FILL_SPECS。
function collectLlmFills(fills: Record<string, unknown>): Extracted[] {
  const collected: Extracted[] = [];
  const pending = (id: FillId) => !answeredIds.has(id);
  const isInt = (v: unknown, min: number, max: number): v is number =>
    typeof v === "number" && Number.isInteger(v) && v >= min && v <= max;
  const add = <K extends FillId>(id: K, value: FillValue<K>) => {
    if (pending(id)) collected.push(fill(id, value));
  };

  if (typeof fills.county === "string" && meta) {
    const county = resolveCounty(fills.county);
    if (county) add("county", county);
  }
  if (typeof fills.district === "string" && form.county && meta) {
    const district = resolveDistrict(fills.district);
    if (district) add("district", district);
  }
  if (isInt(fills.age, 1, 119)) add("age", fills.age);
  if (fills.married === false) add("marital", false);
  if (isInt(fills.num_children, 0, 20)) add("num_children", fills.num_children);
  if (
    fills.disadvantage === "none" ||
    fills.disadvantage === "mid_low_income" ||
    fills.disadvantage === "low_income"
  ) {
    add("disadvantage", fills.disadvantage);
  }
  if (typeof fills.social_disadvantage === "boolean") {
    add("social_disadvantage", fills.social_disadvantage);
  }
  if (isInt(fills.household_size, 1, 30)) add("household_size", fills.household_size);
  if (isInt(fills.monthly_income_total, 0, Number.MAX_SAFE_INTEGER)) {
    add("monthly_income_total", fills.monthly_income_total);
  }
  if (typeof fills.owns_home === "boolean") add("owns_home", fills.owns_home);
  if (typeof fills.housing_legal === "boolean") add("housing_legal", fills.housing_legal);
  return collected;
}

// 回到問卷：跳到第一個未回答的可見題；全數完成且尚未出結果則直接送出試算。
function resumeQuestionnaire(): void {
  // qaMode 可與 topicChosen 並存（問卷中切到純問答主題，進度保留、暫不續問）
  if (qaMode) {
    renderTopicPills();
    return;
  }
  if (!topicChosen) {
    renderTopicPills(); // 選單文字只在開場貼一次，之後只重掛主題選項
    return;
  }
  const index = seekFirstUnanswered();
  if (index < QUESTIONS.length) presentQuestion(QUESTIONS[index]);
  else if (!lastResultEl) void submitEstimate();
}

// 依答案中首次出現順序把引用重編號為 1..k（answer 內的 [原編號] 同步改寫），
// 讓全語料模式的三位數來源編號在 chip 與左欄都收斂成連號。
function renumberCitations(
  answerText: string,
  citations: Citation[],
): { answer: string; citations: Citation[] } {
  const marker = citationMarker();
  const order: number[] = [];
  for (const m of answerText.matchAll(marker)) {
    const n = Number(m[1]);
    if (citations.some((c) => c.n === n) && !order.includes(n)) order.push(n);
  }
  if (!order.length) return { answer: answerText, citations };
  const map = new Map(order.map((n, i) => [n, i + 1]));
  const newAnswer = answerText.replace(marker, (original, d) => {
    const renumbered = map.get(Number(d));
    return renumbered ? `[${renumbered}]` : original;
  });
  const newCitations = order.map((n, i) => ({ ...citations.find((c) => c.n === n)!, n: i + 1 }));
  return { answer: newAnswer, citations: newCitations };
}

// 呼叫問答並渲染回覆（不含使用者泡泡與回題邏輯）：來源先到先渲染左欄，文字逐段追加，
// 結束後整段重渲染成含 [n] chip 的版本。
// 回傳 refusal＝本次是否為離題/婉拒；pendingFills＝抽出但尚未套用的欄位，
// 一律交由呼叫端先向使用者確認再填入。
async function answerQuestionInline(
  text: string,
): Promise<{ refusal: boolean; pendingFills: Extracted[] }> {
  lastChatQuery = text; // 供引用原文做關鍵字定位
  setChatBusy(true);
  const thinking = appendThinkingBubble("思考中");
  let citations: Citation[] = [];
  let answer = "";
  let pendingFills: Extracted[] = [];
  let gotUnderstanding = false;
  let intentSeen = "";
  let refusal = false;
  let streamBubble: HTMLDivElement | null = null;

  const collectLocalFallbackFills = () => {
    // 前置理解未啟用/失敗時的備援：本地 regex 擷取，同樣待確認不直接套用
    if (!pendingFills.length) pendingFills = extractFromFreeText(text);
  };

  try {
    const { generated } = await apiPostChatStream(text, chatTopic, thinkingMode, {
      onUnderstanding: (understanding) => {
        gotUnderstanding = true;
        intentSeen = understanding.intent;
        if (understanding.intent === "offtopic") refusal = true;
        pendingFills = collectLlmFills(understanding.fills); // 待確認，不直接套用
        thinking.setLabel("查找相關法規中");
        scrollChat();
      },
      onCitations: (received) => {
        citations = received;
        if (citations.length) {
          renderSourcesPanel(citations);
          thinking.setLabel(`找到 ${citations.length} 條相關依據，整理回答中`);
        }
      },
      onDelta: (delta) => {
        answer += delta;
        if (!streamBubble) {
          thinking.bubble.remove();
          streamBubble = appendBotBubble("");
          streamBubble.classList.add("whitespace-pre-wrap");
        }
        renderMarkdown(streamBubble, answer, new Map(citations.map((c) => [c.n, c])));
        scrollChat();
      },
    });
    if (streamBubble) (streamBubble as HTMLDivElement).remove();
    else thinking.bubble.remove();
    if (!gotUnderstanding) collectLocalFallbackFills();
    if (answer) {
      let finalAnswer = answer;
      let finalCitations = citations;
      if (generated) {
        ({ answer: finalAnswer, citations: finalCitations } = renumberCitations(answer, citations));
      }
      // LLM 生成卻沒寫 [n] 引用（婉拒/查無依據）時不在句尾硬掛 chip
      appendBotAnswer(finalAnswer, finalCitations, !generated);
      // 來源收斂：檢索到的只是候選，左欄只留答案實際用到的來源。判斷順序為
      // [n] 標記 → 文字列出的法規名稱 → 兩者皆無才清空，不擺無關法條充數。
      if (generated && finalCitations.length) {
        const citedNs = new Set(
          [...finalAnswer.matchAll(citationMarker())].map((m) => Number(m[1])),
        );
        let used = finalCitations.filter((c) => citedNs.has(c.n));
        if (!used.length) {
          used = finalCitations.filter((c) => finalAnswer.includes(c.law_name));
        }
        if (used.length) renderSourcesPanel(used);
        else renderSourcesEmpty();
      } else if (generated) {
        renderSourcesEmpty(); // 生成但零引用：左欄不殘留上一題的來源
        refusal = true; // 主題範圍婉拒或查無依據
      }
    } else if (!pendingFills.length) {
      appendBotBubble(
        gotUnderstanding
          ? "這則訊息我看過了，沒有需要記錄的資料。想試算請繼續回答問題，也可以直接問我補貼法規。"
          : "問答服務暫時無法連線，請稍後再試。",
      );
    }
  } catch {
    thinking.bubble.remove();
    if (streamBubble) (streamBubble as HTMLDivElement).remove();
    collectLocalFallbackFills(); // 連線失敗也不丟失可擷取的自述資料
    appendBotBubble("問答服務暫時無法連線，請稍後再試。");
  } finally {
    setChatBusy(false);
  }
  // 零命中的罐頭婉拒（如在租補主題問長照）也視為婉拒，才會附上切換提示
  if (answer && !refusal && citations.length === 0 && (intentSeen === "question" || intentSeen === "mixed")) {
    refusal = true;
  }
  return { refusal, pendingFills };
}

// 插話/自由輸入：交給後端前置理解（意圖分類、欄位擷取、必要時檢索生成），完成後回題。
async function handleInterruption(text: string): Promise<void> {
  appendUserBubble(text);
  elFreeText.value = "";
  logFlow("自由輸入（交由前置理解）", text);
  const { refusal, pendingFills } = await answerQuestionInline(text);
  // 在租補問卷中問了別的主題：婉拒時附上切換入口，不讓對話走進死路
  if (refusal && topicChosen && !qaMode) {
    appendBotBubble("如果你想問的是其他主題（例如長照3.0），點下方「⇄ 切換主題」就能切換，試算進度會保留。");
  }
  if (pendingFills.length) {
    presentFillsConfirmation(pendingFills); // 確認後才回到問卷
    return;
  }
  resumeQuestionnaire();
}

function onFreeTextSubmit(): void {
  if (chatBusy) return;
  const raw = elFreeText.value.trim();
  if (!raw) return;
  const question = currentQuestion();
  // 短輸入（如「台北」「28」「未婚」）走本地精準比對，即時免 LLM；長句一律交給
  // 前置理解，否則部分比對會把「我在台北市租屋，28歲單身」整句吃掉只填縣市。
  const terse = raw.replace(/\s/g, "").length <= 8;
  if (question && terse) {
    const pending = resolvePendingAnswer(question, raw);
    if (pending) {
      // 回覆的就是當前提問 → 直接填入；確認機制只用於前置理解抽出的其他欄位
      appendUserBubble(raw);
      elFreeText.value = "";
      pending.commit();
      return;
    }
  }
  void handleInterruption(raw);
}

async function submitEstimate(): Promise<void> {
  // 右欄只在「提出下一題」時重繪；修改已答欄位而問卷已完成時不會再有下一題，
  // 右欄會停在舊值、與結果卡的金額互相矛盾。試算前重繪一次，確保畫面上的
  // 輸入與這次算出來的結果是同一組。
  renderPanel();
  appendBotBubble("好的，我幫你估算中…");
  const payload: EstimatePayload = {
    county: form.county!,
    district: form.district ?? null,
    age: form.age!,
    married: form.married ?? false,
    newlywed: form.newlywed ?? false,
    marriage_after_115: form.marriage_after_115 ?? false,
    num_children: form.num_children ?? 0,
    has_post_115_newborn: form.has_post_115_newborn ?? false,
    owns_home: form.owns_home ?? false,
    monthly_income_total: form.monthly_income_total ?? null,
    income_below_threshold: form.income_below_threshold ?? null,
    household_size: form.household_size ?? null,
    housing_legal: form.housing_legal ?? true,
    other_housing_subsidy: form.other_housing_subsidy ?? false,
    disadvantage: form.disadvantage ?? "none",
    social_disadvantage: form.social_disadvantage ?? false,
  };
  try {
    const result = await apiPostEstimate(payload);
    renderResult(result);
  } catch {
    appendBotBubble("估算服務暫時無法連線，請確認後端已啟動後重新整理再試。");
  }
}

function renderResult(result: CalcResult): void {
  const wrap = createEl("div", "space-y-2");
  const card = createEl(
    "div",
    "bubble rounded-2xl border border-gray-200 bg-white p-4 shadow-sm dark:border-gray-700 dark:bg-gray-900",
  );
  if (result.eligible && result.estimated_amount !== null) {
    card.appendChild(createEl("div", "text-sm text-gray-500 dark:text-gray-400", "初步估算・每月最高補貼"));
    card.appendChild(
      createEl(
        "div",
        "my-1 text-3xl font-bold text-brand dark:text-brand-light",
        `約 ${result.estimated_amount.toLocaleString()} 元`,
      ),
    );
    card.appendChild(
      createEl("div", "mb-3 text-xs text-gray-400 dark:text-gray-500", `第 ${result.level} 級・規則版本 ${result.rule_version}`),
    );
  } else {
    card.appendChild(
      createEl("div", "my-1 text-xl font-bold text-red-600 dark:text-red-400", "依你提供的資訊，初步不符合申請資格"),
    );
    const list = createEl("ul", "mb-3 mt-1 list-disc pl-5 text-sm text-gray-700 dark:text-gray-300");
    for (const reason of result.ineligible_reasons) list.appendChild(createEl("li", "", reason));
    card.appendChild(list);
  }

  const stepsBox = createEl("div", "space-y-1.5 rounded-xl bg-gray-50 p-3 text-sm dark:bg-gray-800/60");
  stepsBox.appendChild(createEl("div", "mb-1 font-medium text-gray-700 dark:text-gray-200", "計算與判定依據"));
  for (const step of result.steps) {
    const row = createEl("div", "flex items-start gap-2 text-gray-700 dark:text-gray-300");
    row.appendChild(
      createEl("span", "mt-0.5 shrink-0 rounded bg-brand-soft px-1.5 text-xs text-brand dark:bg-brand-soft-dark dark:text-brand-light", step.label),
    );
    const detail = createEl("span", "", step.detail);
    if (step.source_url) {
      detail.append(
        " ",
        createLink("ml-1 text-xs text-brand underline dark:text-brand-light", "來源", step.source_url),
      );
    }
    row.appendChild(detail);
    stepsBox.appendChild(row);
  }
  card.appendChild(stepsBox);

  if (result.warnings.length) {
    const warnList = createEl("ul", "mt-2 list-disc pl-5 text-xs text-amber-700 dark:text-amber-300");
    for (const warning of result.warnings) warnList.appendChild(createEl("li", "", warning));
    card.appendChild(warnList);
  }
  // 導向官方線上申請：本專案由國土署 has.nlma.gov.tw 受理
  const applyBox = createEl("div", "mt-3 flex flex-wrap items-center gap-2");
  applyBox.appendChild(
    createLink(
      result.eligible
        ? "rounded-full bg-brand px-5 py-2 text-sm font-medium text-white transition hover:bg-brand-dark"
        : "text-xs text-brand underline dark:text-brand-light",
      result.eligible ? "前往官方網站線上申請" : "到官方網站確認申請資格",
      "https://has.nlma.gov.tw/house300e/",
    ),
  );
  if (result.eligible) {
    applyBox.appendChild(
      createEl("span", "text-xs text-gray-400 dark:text-gray-500", "受理期間與應備文件依官方公告為準"),
    );
  }
  card.appendChild(applyBox);
  card.appendChild(
    createEl("div", "mt-3 border-t border-gray-100 pt-2 text-xs text-gray-400 dark:border-gray-800 dark:text-gray-500", result.disclaimer),
  );
  wrap.appendChild(card);
  wrap.appendChild(
    createEl(
      "div",
      "text-xs text-gray-400 dark:text-gray-500",
      "想改哪一項？點右側「已了解的資訊」旁的「修改」即可重算。",
    ),
  );
  elChat.appendChild(wrap);
  lastResultEl = wrap;
  scrollChat();

  // 左欄顯示本次判定實際引用的法規原文；引句由後端逐字挑選，整句標亮
  if (result.citations?.length) renderSourcesPanel(result.citations);

  elQuick.replaceChildren(createPill("全部重新試算", () => location.reload()), createTopicSwitchPill());
}

function buildLayout(): void {
  const app = document.getElementById("app")!;
  app.innerHTML = `
  <header class="border-b border-gray-200 bg-white dark:border-gray-800 dark:bg-gray-900">
    <div class="flex items-center justify-between px-6 py-3">
      <div class="flex items-center gap-3">
        <div class="grid h-11 w-11 place-items-center rounded-xl bg-brand text-lg font-bold text-white">補</div>
        <div>
          <div class="font-bold text-gray-900 dark:text-gray-100">補貼查詢助手</div>
          <div class="text-xs text-gray-500 dark:text-gray-400">補貼查詢助手</div>
        </div>
      </div>
      <div class="flex items-center gap-3">
        <span class="rounded-full bg-amber-50 px-3 py-1 text-xs text-amber-700 dark:bg-amber-900/30 dark:text-amber-300">非官方工具・僅供參考</span>
        <button id="theme-toggle" aria-label="切換深淺色主題"
          class="relative h-6 w-11 shrink-0 rounded-full bg-gray-300 transition-colors dark:bg-brand">
          <span id="theme-knob"
            class="absolute left-0.5 top-0.5 grid h-5 w-5 place-items-center rounded-full bg-white text-[11px] shadow transition-transform dark:translate-x-5">☀️</span>
        </button>
      </div>
    </div>
  </header>

  <main class="w-full px-6 py-8">
    <h1 class="text-center text-3xl font-bold text-gray-900 dark:text-gray-100">回答幾個問題，<span class="text-brand dark:text-brand-light">3 分鐘</span>幫你找出可以申請的補助</h1>
    <p class="mt-2 text-center text-sm text-gray-500 dark:text-gray-400">不會儲存你的資料。試算結果附完整計算式與官方來源。</p>

    <div class="mt-8 grid gap-4 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.5fr)_minmax(0,0.85fr)]">
      <aside class="flex max-h-[560px] flex-col rounded-2xl border border-gray-200 bg-white dark:border-gray-800 dark:bg-gray-900">
        <div class="border-b border-gray-100 px-4 py-3 text-sm font-medium text-gray-500 dark:border-gray-800 dark:text-gray-400">來源</div>
        <div id="sources" class="flex-1 space-y-3 overflow-y-auto px-4 py-4"></div>
      </aside>

      <section class="flex flex-col rounded-2xl border border-gray-200 bg-white dark:border-gray-800 dark:bg-gray-900">
        <div class="flex items-center justify-between border-b border-gray-100 px-4 py-3 dark:border-gray-800">
          <span class="text-sm font-medium text-gray-500 dark:text-gray-400">對話</span>
          <span id="qprogress-text" class="text-xs text-gray-400 dark:text-gray-500"></span>
        </div>
        <div class="h-0.5 w-full bg-gray-100 dark:bg-gray-800" role="progressbar" aria-label="問卷進度">
          <div id="qprogress" class="h-full w-0 bg-brand transition-all duration-500 dark:bg-brand-light"></div>
        </div>
        <div id="chat" class="flex h-[400px] flex-col gap-2.5 overflow-y-auto px-4 py-4"></div>
        <div id="quick" class="flex flex-wrap gap-2 px-4"></div>
        <div class="mt-3 flex items-center gap-2 border-t border-gray-100 px-4 py-3 dark:border-gray-800">
          <button id="thinking-toggle" aria-label="切換 LLM 思考模式" title="開啟後回答前先深入思考：更準確但較慢"
            class="h-10 shrink-0 rounded-full border px-3 text-xs transition"></button>
          <input id="freetext" type="text" placeholder="也可以直接輸入回答…"
            class="flex-1 rounded-full border border-gray-300 px-4 py-2.5 text-sm outline-none focus:border-brand dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100 dark:placeholder-gray-500" />
          <button id="send" aria-label="送出"
            class="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-brand text-white transition hover:bg-brand-dark">↑</button>
        </div>
      </section>

      <aside class="rounded-2xl border border-gray-200 bg-white p-4 dark:border-gray-800 dark:bg-gray-900">
        <div class="mb-1 flex items-center justify-between">
          <span class="text-sm font-medium text-gray-700 dark:text-gray-200">已了解的資訊</span>
          <span id="count" class="text-sm text-gray-400 dark:text-gray-500">0 / 0 項</span>
        </div>
        <div id="panel"></div>
        <div class="mt-3 text-xs text-gray-400 dark:text-gray-500">🔒 此網站不會儲存個人資料</div>
      </aside>
    </div>

    <footer class="mt-8 space-y-1 text-center text-xs text-gray-400 dark:text-gray-500">
      <p>資料依據：三百億元中央擴大租金補貼作業規定（規則版本 <span id="ver">—</span>）、長照十年計畫3.0官方文件、產業新尖兵計畫與就業保險相關法規。金額為估算，正式以各主管機關核定結果為準。</p>
      <p class="text-amber-600 dark:text-amber-400">⚠️ 防詐提醒：政府不會要求你操作 ATM、點擊簡訊連結或提供銀行密碼領補助。</p>
    </footer>
  </main>`;
  elChat = document.getElementById("chat") as HTMLDivElement;
  elQuick = document.getElementById("quick") as HTMLDivElement;
  elFreeText = document.getElementById("freetext") as HTMLInputElement;
  elPanel = document.getElementById("panel") as HTMLDivElement;
  elCount = document.getElementById("count") as HTMLSpanElement;
  elSources = document.getElementById("sources") as HTMLDivElement;
  elQProgress = document.getElementById("qprogress") as HTMLDivElement;
  renderSourcesEmpty();

  elSend = document.getElementById("send") as HTMLButtonElement;
  elSend.onclick = onFreeTextSubmit;
  elFreeText.onkeydown = (event) => {
    // isComposing：擋掉注音/拼音選字時的 Enter
    if (event.key === "Enter" && !event.isComposing) onFreeTextSubmit();
  };

  // 深淺色：切換 html.dark 並記憶；index.html 於首繪前套用以免閃爍
  const themeToggle = document.getElementById("theme-toggle") as HTMLButtonElement;
  const themeKnob = document.getElementById("theme-knob") as HTMLSpanElement;
  const syncThemeKnob = () => {
    themeKnob.textContent = document.documentElement.classList.contains("dark") ? "🌙" : "☀️";
  };
  themeToggle.onclick = () => {
    const dark = document.documentElement.classList.toggle("dark");
    localStorage.setItem("theme", dark ? "dark" : "light");
    syncThemeKnob();
  };
  syncThemeKnob();

  const thinkingToggle = document.getElementById("thinking-toggle") as HTMLButtonElement;
  const syncThinkingToggle = () => {
    thinkingToggle.textContent = thinkingMode ? "💭 思考：開" : "💭 思考：關";
    thinkingToggle.className = thinkingMode
      ? "h-10 shrink-0 rounded-full border border-brand bg-brand-soft px-3 text-xs text-brand transition dark:border-brand-light dark:bg-brand-soft-dark dark:text-brand-light"
      : "h-10 shrink-0 rounded-full border border-gray-300 px-3 text-xs text-gray-400 transition hover:border-gray-400 hover:text-gray-600 dark:border-gray-600 dark:text-gray-500 dark:hover:text-gray-300";
  };
  thinkingToggle.onclick = () => {
    thinkingMode = !thinkingMode;
    localStorage.setItem("thinking", thinkingMode ? "1" : "0");
    logFlow(`思考模式 ${thinkingMode ? "開" : "關"}`);
    syncThinkingToggle();
  };
  syncThinkingToggle();
}

// 錯誤處理：避免出現白畫面
function showFatalError(message: string): void {
  const app = document.getElementById("app");
  if (app) {
    app.innerHTML = `<div style="max-width:640px;margin:80px auto;padding:24px;border:1px solid #f0c0c0;border-radius:12px;background:#fff5f5;color:#7a2020;font-family:system-ui">
      <div style="font-weight:700;font-size:18px;margin-bottom:8px">頁面發生錯誤</div>
      <div style="font-size:14px">${message}</div>
    </div>`;
  }
}

function showBackendDown(): void {
  elQuick.replaceChildren(createPill("重試連線", () => location.reload()));
  appendBotBubble(
    "無法連線到試算服務（後端未啟動）。請先於 backend 目錄執行 uvicorn app.main:app --port 8000，再點「重試連線」。",
  );
}

window.addEventListener("error", (event) => {
  console.error("[fatal] 未捕捉錯誤", event.error);
  showFatalError(String(event.error?.message ?? event.message));
});
window.addEventListener("unhandledrejection", (event) => {
  console.error("[fatal] 未處理的 Promise 拒絕", event.reason);
});

async function boot(): Promise<void> {
  buildLayout();
  logFlow("版面已建立");
  try {
    meta = await apiGetMeta();
    (document.getElementById("ver") as HTMLElement).textContent = meta.rule_version;
    logFlow(`meta 載入完成，規則版本 ${meta.rule_version}`);
  } catch {
    showBackendDown();
    return;
  }
  presentTopicMenu();
  scrollChatTop(); // 開場訊息較長，一進站要從頂部開始閱讀
}

try {
  void boot();
} catch (error) {
  console.error("[fatal] boot 失敗", error);
  showFatalError(String(error));
}
