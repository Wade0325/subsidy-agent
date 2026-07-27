// 補助健檢頁：個人資料表單（即填即存 localStorage）＋一鍵掃描＋三級卡片儀表板。
// 儀表板三態：✅符合（金額＋依據＋引用）／⚠️缺資料（點缺項聚焦表單）／❌不符合（摺疊）。

import {
  apiPostScan,
  type Citation,
  type CorpusTopic,
  type Meta,
  type SchemeResult,
} from "./api";
import {
  choiceActive,
  cleanProfile,
  loadProfile,
  PROFILE_GROUPS,
  saveProfile,
  type ProfileChoice,
  type ProfileField,
} from "./profile";
import { createCitationBody, createEl, createLink, scrollToFirstMark } from "./ui";

export interface ScanPageDeps {
  getMeta: () => Meta | null;
  onAskDetail: (topic: CorpusTopic) => void;
}

const SELECT_CLASS =
  "w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm text-gray-700 outline-none focus:border-brand dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200";
const NUMBER_CLASS =
  "w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm outline-none focus:border-brand dark:border-gray-600 dark:bg-gray-800 dark:text-gray-100 dark:placeholder-gray-500";
const OPTION_CLASS =
  "rounded-full border border-gray-300 px-2.5 py-1 text-xs text-gray-600 transition hover:border-brand hover:text-brand dark:border-gray-600 dark:text-gray-300 dark:hover:border-brand-light dark:hover:text-brand-light";
const OPTION_ACTIVE_CLASS =
  "rounded-full border border-brand bg-brand-soft px-2.5 py-1 text-xs font-medium text-brand dark:border-brand-light dark:bg-brand-soft-dark dark:text-brand-light";

export function buildScanPage(root: HTMLDivElement, deps: ScanPageDeps): void {
  const profile = loadProfile();

  root.replaceChildren();
  const grid = createEl("div", "grid gap-4 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]");
  root.appendChild(grid);

  // ---- 左：個人資料表單 ----
  const formCard = createEl(
    "section",
    "rounded-2xl border border-gray-200 bg-white p-4 dark:border-gray-800 dark:bg-gray-900",
  );
  const formHead = createEl("div", "mb-2 flex items-center justify-between");
  formHead.appendChild(
    createEl("h2", "text-sm font-medium text-gray-700 dark:text-gray-200", "我的資料"),
  );
  formHead.appendChild(
    createEl("span", "text-[11px] text-gray-400 dark:text-gray-500", "填多少算多少，即填即存"),
  );
  formCard.appendChild(formHead);
  const formBody = createEl("div", "space-y-4");
  formCard.appendChild(formBody);
  grid.appendChild(formCard);

  // ---- 右：掃描與結果 ----
  const resultCard = createEl("section", "space-y-3");
  const runRow = createEl(
    "div",
    "flex items-center gap-3 rounded-2xl border border-gray-200 bg-white p-4 dark:border-gray-800 dark:bg-gray-900",
  );
  const runButton = createEl(
    "button",
    "rounded-full bg-brand px-6 py-2.5 text-sm font-medium text-white transition hover:bg-brand-dark disabled:opacity-50",
    "🔍 掃描可申請的補助",
  );
  runButton.id = "scan-run";
  const status = createEl("span", "text-sm text-gray-400 dark:text-gray-500", "");
  status.id = "scan-status";
  runRow.append(runButton, status);
  resultCard.appendChild(runRow);
  const results = createEl("div", "space-y-3");
  results.id = "scan-results";
  results.appendChild(
    createEl(
      "div",
      "rounded-2xl border border-dashed border-gray-300 p-6 text-center text-sm text-gray-400 dark:border-gray-700 dark:text-gray-500",
      "填好左側資料後按「掃描」，這裡會列出符合、待確認與不符合的補助。",
    ),
  );
  resultCard.appendChild(results);
  grid.appendChild(resultCard);

  const save = () => saveProfile(profile);

  // 所有列只建一次、之後就地更新（hidden 切換、選中樣式、行政區選項）。
  // 不可在互動後整個重繪：數字欄失焦的 change 若觸發重建，會把使用者
  // 「填完數字緊接著點」的按鈕在 mousedown/mouseup 之間換掉、點擊被吞。
  const rowUpdaters: (() => void)[] = [];

  function syncForm(): void {
    for (const update of rowUpdaters) update();
  }

  function renderForm(): void {
    formBody.replaceChildren();
    rowUpdaters.length = 0;
    for (const group of PROFILE_GROUPS) {
      const section = createEl("div");
      section.appendChild(
        createEl(
          "div",
          "mb-1.5 border-b border-gray-100 pb-1 text-xs font-semibold text-gray-500 dark:border-gray-800 dark:text-gray-400",
          group.title,
        ),
      );
      const rows = createEl("div", "space-y-1.5");
      for (const field of group.fields) rows.appendChild(renderFieldRow(field));
      section.appendChild(rows);
      formBody.appendChild(section);
    }
    syncForm();
  }

  function renderFieldRow(field: ProfileField): HTMLDivElement {
    const meta = deps.getMeta();
    const row = createEl(
      "div",
      "grid grid-cols-[9rem_1fr] items-center gap-2 rounded-lg px-1.5 py-1 transition",
    );
    row.id = `pf-${field.field}`;
    const labelBox = createEl("div");
    labelBox.appendChild(
      createEl("div", "text-[13px] text-gray-700 dark:text-gray-200", field.label),
    );
    if (field.hint) {
      labelBox.appendChild(
        createEl("div", "text-[11px] leading-tight text-gray-400 dark:text-gray-500", field.hint),
      );
    }
    row.appendChild(labelBox);

    let updateControl: () => void = () => {};

    if (field.kind === "number") {
      const input = createEl("input", NUMBER_CLASS);
      input.type = "number";
      if (field.float) input.step = "0.1";
      input.placeholder = field.placeholder ?? "";
      const current = profile[field.field];
      if (typeof current === "number") input.value = String(current);
      input.oninput = () => {
        const parsed = field.float ? parseFloat(input.value) : parseInt(input.value, 10);
        if (Number.isFinite(parsed) && parsed >= 0) {
          (profile[field.field] as number | undefined) = parsed;
        } else {
          delete profile[field.field];
        }
        save();
        syncForm(); // 條件欄位（如子女數→新生兒題）隨值即時顯隱；不重建、不清輸入
      };
      row.appendChild(input);
    } else if (field.kind === "county" || field.kind === "district") {
      const select = createEl("select", SELECT_CLASS);
      let renderedOptions = ""; // 行政區選項依縣市而變，就地換選項
      const fillOptions = () => {
        const options =
          field.kind === "county"
            ? (meta?.counties ?? [])
            : (meta?.district_counties[profile.county ?? ""] ?? []);
        const key = options.join("|");
        if (key === renderedOptions) return;
        renderedOptions = key;
        select.replaceChildren();
        const placeholder = createEl("option", "", "請選擇");
        placeholder.value = "";
        select.appendChild(placeholder);
        for (const name of options) {
          const option = createEl("option", "", name);
          option.value = name;
          select.appendChild(option);
        }
      };
      select.onchange = () => {
        if (select.value) {
          (profile[field.field] as string | undefined) = select.value;
          if (field.field === "county") delete profile.district; // 換縣市要重選行政區
        } else {
          delete profile[field.field];
        }
        save();
        syncForm();
      };
      updateControl = () => {
        fillOptions();
        const current = profile[field.field];
        select.value = typeof current === "string" ? current : "";
      };
      row.appendChild(select);
    } else {
      const box = createEl("div", "flex flex-wrap gap-1");
      const buttons: [HTMLButtonElement, ProfileChoice][] = [];
      for (const choice of field.choices ?? []) {
        const button = createEl("button", OPTION_CLASS, choice.label);
        button.onclick = () => {
          Object.assign(profile, choice.set);
          save();
          syncForm();
        };
        buttons.push([button, choice]);
        box.appendChild(button);
      }
      updateControl = () => {
        for (const [button, choice] of buttons) {
          button.className = choiceActive(choice, profile) ? OPTION_ACTIVE_CLASS : OPTION_CLASS;
        }
      };
      row.appendChild(box);
    }

    rowUpdaters.push(() => {
      row.hidden = !!field.when && !field.when(profile, deps.getMeta());
      updateControl();
    });
    return row;
  }

  function focusField(field: string): void {
    syncForm(); // 確保條件欄位已依最新資料顯示
    const row = document.getElementById(`pf-${field}`);
    if (!row) return;
    row.scrollIntoView({ behavior: "smooth", block: "center" });
    row.classList.add("ring-2", "ring-amber-400", "bg-amber-50", "dark:bg-amber-900/20");
    window.setTimeout(
      () => row.classList.remove("ring-2", "ring-amber-400", "bg-amber-50", "dark:bg-amber-900/20"),
      1800,
    );
  }

  async function runScan(): Promise<void> {
    runButton.disabled = true;
    status.textContent = "掃描中…";
    try {
      const response = await apiPostScan(cleanProfile(profile));
      status.textContent = `已掃描 ${response.results.length} 個方案`;
      renderScanDashboard(results, response.results, deps, focusField);
    } catch {
      status.textContent = "";
      results.replaceChildren(
        createEl(
          "div",
          "rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300",
          "掃描服務暫時無法連線，請確認後端已啟動後再試。",
        ),
      );
    } finally {
      runButton.disabled = false;
    }
  }

  runButton.onclick = () => void runScan();
  renderForm();
}

// ---------- 三級卡片儀表板 ----------

function renderScanDashboard(
  container: HTMLDivElement,
  results: SchemeResult[],
  deps: ScanPageDeps,
  focusField: (field: string) => void,
): void {
  container.replaceChildren();
  const eligible = results.filter((r) => r.status === "eligible");
  const missing = results.filter((r) => r.status === "missing_info");
  const ineligible = results.filter((r) => r.status === "ineligible");

  if (eligible.length) {
    container.appendChild(sectionTitle(`✅ 符合（${eligible.length}）`));
    for (const r of eligible) container.appendChild(eligibleCard(r, deps));
  }
  if (missing.length) {
    container.appendChild(
      sectionTitle(`⚠️ 再補幾題就能確認（${missing.length}）`),
    );
    for (const r of missing) container.appendChild(missingCard(r, focusField));
  }
  if (ineligible.length) {
    const details = createEl("details", "");
    details.id = "scan-ineligible";
    const summary = createEl(
      "summary",
      "cursor-pointer select-none text-sm font-medium text-gray-500 dark:text-gray-400",
      `❌ 不符合（${ineligible.length}）—點開看原因`,
    );
    details.appendChild(summary);
    const box = createEl("div", "mt-2 space-y-2");
    for (const r of ineligible) box.appendChild(ineligibleCard(r, deps));
    details.appendChild(box);
    container.appendChild(details);
  }
  if (results.length) {
    container.appendChild(
      createEl("div", "text-xs text-gray-400 dark:text-gray-500", results[0].disclaimer),
    );
  }
}

function sectionTitle(text: string): HTMLElement {
  return createEl("div", "pt-1 text-sm font-semibold text-gray-700 dark:text-gray-200", text);
}

function cardShell(r: SchemeResult, borderClass: string): HTMLDivElement {
  const card = createEl(
    "div",
    `rounded-2xl border ${borderClass} bg-white p-4 dark:bg-gray-900`,
  );
  card.id = `card-${r.scheme_id}`;
  return card;
}

function askDetailButton(r: SchemeResult, deps: ScanPageDeps): HTMLButtonElement {
  const button = createEl(
    "button",
    "rounded-full border border-brand px-3.5 py-1.5 text-xs text-brand transition hover:bg-brand hover:text-white dark:border-brand-light dark:text-brand-light",
    "💬 問細節",
  );
  button.id = `ask-${r.scheme_id}`;
  button.onclick = () => deps.onAskDetail(r.topic);
  return button;
}

function stepsBlock(r: SchemeResult): HTMLElement {
  const box = createEl("div", "space-y-1.5 rounded-xl bg-gray-50 p-3 text-[13px] dark:bg-gray-800/60");
  for (const step of r.steps) {
    const row = createEl("div", "flex items-start gap-2 text-gray-700 dark:text-gray-300");
    row.appendChild(
      createEl(
        "span",
        "mt-0.5 shrink-0 rounded bg-brand-soft px-1.5 text-xs text-brand dark:bg-brand-soft-dark dark:text-brand-light",
        step.label,
      ),
    );
    const detail = createEl("span", "", step.detail);
    if (step.source_url) {
      detail.append(
        " ",
        createLink("ml-1 text-xs text-brand underline dark:text-brand-light", "來源", step.source_url),
      );
    }
    row.appendChild(detail);
    box.appendChild(row);
  }
  return box;
}

function citationsBlock(citations: Citation[]): HTMLElement {
  const box = createEl("div", "space-y-2");
  const bodies: HTMLDivElement[] = [];
  for (const c of citations) {
    const item = createEl(
      "div",
      "rounded-xl border border-gray-100 bg-gray-50 p-2.5 dark:border-gray-800 dark:bg-gray-800/60",
    );
    item.appendChild(
      createEl("div", "mb-1 text-xs font-medium text-gray-700 dark:text-gray-200", `${c.law_name} ${c.ref}`),
    );
    const body = createCitationBody(c, "max-h-32");
    bodies.push(body);
    item.appendChild(body);
    const foot = createEl("div", "mt-1 flex items-center justify-between");
    foot.appendChild(createEl("span", "text-[11px] text-gray-400 dark:text-gray-500", c.revised));
    foot.appendChild(createLink("text-xs text-brand underline dark:text-brand-light", "官方來源", c.url));
    item.appendChild(foot);
    box.appendChild(item);
  }
  // 展開時才有版面資訊可捲到引句
  queueMicrotask(() => bodies.forEach(scrollToFirstMark));
  return box;
}

function detailsBlock(label: string, content: HTMLElement, onOpen?: () => void): HTMLElement {
  const details = createEl("details", "mt-2");
  const summary = createEl(
    "summary",
    "cursor-pointer select-none text-xs text-gray-500 hover:text-brand dark:text-gray-400 dark:hover:text-brand-light",
    label,
  );
  details.append(summary, content);
  if (onOpen) details.addEventListener("toggle", () => details.open && onOpen());
  return details;
}

function warningsList(r: SchemeResult): HTMLElement | null {
  if (!r.warnings.length) return null;
  const list = createEl("ul", "mt-2 list-disc pl-5 text-xs text-amber-700 dark:text-amber-300");
  for (const w of r.warnings) list.appendChild(createEl("li", "", w));
  return list;
}

function eligibleCard(r: SchemeResult, deps: ScanPageDeps): HTMLDivElement {
  const card = cardShell(r, "border-emerald-300 dark:border-emerald-800");
  const head = createEl("div", "flex items-start justify-between gap-3");
  const title = createEl("div");
  title.appendChild(createEl("div", "font-medium text-gray-800 dark:text-gray-100", r.name));
  if (r.reasons.length) {
    title.appendChild(
      createEl("div", "mt-0.5 text-xs text-gray-500 dark:text-gray-400", r.reasons[0]),
    );
  }
  head.appendChild(title);
  if (r.estimated_amount != null) {
    const amount = createEl("div", "shrink-0 text-right");
    amount.appendChild(
      createEl("div", "text-[11px] text-gray-400 dark:text-gray-500", r.amount_unit ?? ""),
    );
    amount.appendChild(
      createEl(
        "div",
        "text-xl font-bold text-brand dark:text-brand-light",
        `${r.estimated_amount.toLocaleString()} 元`,
      ),
    );
    head.appendChild(amount);
  }
  card.appendChild(head);

  const cites = citationsBlock(r.citations);
  const inner = createEl("div", "space-y-2");
  inner.appendChild(stepsBlock(r));
  inner.appendChild(cites);
  card.appendChild(
    detailsBlock(`判定依據與法規原文（${r.citations.length} 則）`, inner, () =>
      cites.querySelectorAll("div.relative").forEach((b) => scrollToFirstMark(b as HTMLElement)),
    ),
  );
  const warn = warningsList(r);
  if (warn) card.appendChild(warn);
  const foot = createEl("div", "mt-3 flex items-center gap-2");
  foot.appendChild(askDetailButton(r, deps));
  card.appendChild(foot);
  return card;
}

function missingCard(r: SchemeResult, focusField: (field: string) => void): HTMLDivElement {
  const card = cardShell(r, "border-amber-300 dark:border-amber-800");
  card.appendChild(createEl("div", "font-medium text-gray-800 dark:text-gray-100", r.name));
  const list = createEl("div", "mt-2 flex flex-wrap gap-1.5");
  for (const m of r.missing_fields) {
    const button = createEl(
      "button",
      "rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs text-amber-800 transition hover:border-amber-500 dark:border-amber-700 dark:bg-amber-900/30 dark:text-amber-200",
      `補「${m.label}」`,
    );
    button.id = `fill-${r.scheme_id}-${m.field}`;
    if (m.hint) button.title = m.hint;
    button.onclick = () => focusField(m.field);
    list.appendChild(button);
  }
  card.appendChild(list);
  const hints = r.missing_fields.filter((m) => m.hint);
  if (hints.length) {
    const hintList = createEl("ul", "mt-2 list-disc pl-5 text-[11px] text-gray-400 dark:text-gray-500");
    for (const m of hints) hintList.appendChild(createEl("li", "", `${m.label}：${m.hint}`));
    card.appendChild(hintList);
  }
  card.appendChild(
    createEl(
      "div",
      "mt-2 text-[11px] text-gray-400 dark:text-gray-500",
      "補好資料後再按一次「掃描」即可更新結果。",
    ),
  );
  return card;
}

function ineligibleCard(r: SchemeResult, deps: ScanPageDeps): HTMLDivElement {
  const card = cardShell(r, "border-gray-200 dark:border-gray-800");
  card.appendChild(createEl("div", "font-medium text-gray-600 dark:text-gray-300", r.name));
  const list = createEl("ul", "mt-1 list-disc pl-5 text-xs text-gray-500 dark:text-gray-400");
  for (const reason of r.reasons) list.appendChild(createEl("li", "", reason));
  card.appendChild(list);
  if (r.citations.length) {
    const cites = citationsBlock(r.citations);
    card.appendChild(
      detailsBlock(`法規依據（${r.citations.length} 則）`, cites, () =>
        cites.querySelectorAll("div.relative").forEach((b) => scrollToFirstMark(b as HTMLElement)),
      ),
    );
  }
  const foot = createEl("div", "mt-2");
  foot.appendChild(askDetailButton(r, deps));
  card.appendChild(foot);
  return card;
}
