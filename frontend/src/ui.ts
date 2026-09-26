// 跨頁共用的 UI 原子與引用渲染（自 main.ts 抽出，供問答頁與補助健檢頁共用）。
// 原則：不持有頁面狀態——原本依賴的全域 lastChatQuery 改為參數 fallbackQuery 傳入。

import { type Citation } from "./api";

export function createEl<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className = "",
  text = "",
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

export function createPill(label: string, onClick: () => void): HTMLButtonElement {
  const button = createEl(
    "button",
    "rounded-full border border-gray-300 bg-white px-4 py-2 text-sm text-gray-700 transition hover:border-brand hover:text-brand focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200 dark:hover:border-brand-light dark:hover:text-brand-light dark:focus-visible:outline-brand-light",
    label,
  );
  button.onclick = onClick;
  return button;
}

export function createSelect(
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

export function createLink(className: string, text: string, href: string): HTMLAnchorElement {
  const link = createEl("a", className, text);
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

// ---------- 引用來源：關鍵字標亮 + 原文卡 + 懸停彈窗 ----------

export const HIGHLIGHT_CLASS =
  "rounded-sm bg-amber-200 px-0.5 text-gray-900 dark:bg-amber-400/30 dark:text-amber-100";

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

// 標亮優先序：答案引用到的句段（only 指定時只標這幾段，如某個 [n.k] 標記）→
// 試算引句 → 以 fallbackQuery（產生本批引用的提問）做關鍵字定位
function renderCitationBody(c: Citation, fallbackQuery: string, only?: number[]): DocumentFragment {
  const picked = (c.segments ?? []).filter((s) => !only?.length || only.includes(s.k));
  if (picked.length) {
    const frag = document.createDocumentFragment();
    let cursor = 0;
    for (const s of [...picked].sort((a, b) => a.start - b.start)) {
      if (s.start < cursor || s.end > c.text.length) continue;
      if (s.start > cursor) frag.append(c.text.slice(cursor, s.start));
      frag.append(createEl("mark", HIGHLIGHT_CLASS, c.text.slice(s.start, s.end)));
      cursor = s.end;
    }
    frag.append(c.text.slice(cursor));
    return frag;
  }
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
  return renderHighlighted(c.text, fallbackQuery ? extractKeywords(fallbackQuery, c.text) : []);
}

// relative 不可拿掉：mark.offsetTop 需以此容器為基準才能捲到關鍵字那一行
export function createCitationBody(
  c: Citation,
  maxHeightClass: string,
  fallbackQuery = "",
  only?: number[],
): HTMLDivElement {
  const body = createEl(
    "div",
    `relative ${maxHeightClass} overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-gray-600 dark:text-gray-300`,
  );
  body.appendChild(renderCitationBody(c, fallbackQuery, only));
  return body;
}

// 捲到最長（最具體）標記的第一次出現處；容器需為 relative 定位
export function scrollToFirstMark(container: HTMLElement): void {
  const marks = [...container.querySelectorAll("mark")] as HTMLElement[];
  if (!marks.length) return;
  const maxLen = Math.max(...marks.map((m) => m.textContent?.length ?? 0));
  const target = marks.find((m) => (m.textContent?.length ?? 0) === maxLen)!;
  container.scrollTop = Math.max(0, target.offsetTop - container.clientHeight / 2);
}

let popupEl: HTMLDivElement | null = null;
let hidePopupTimer: number | undefined;

function getPopup(): HTMLDivElement {
  if (!popupEl) {
    popupEl = createEl("div", "citation-popup hidden");
    popupEl.onmouseenter = () => window.clearTimeout(hidePopupTimer);
    popupEl.onmouseleave = () => scheduleHidePopup();
    document.body.appendChild(popupEl);
  }
  return popupEl;
}

export function showCitationPopup(
  anchor: HTMLElement,
  c: Citation,
  fallbackQuery = "",
  only?: number[],
): void {
  window.clearTimeout(hidePopupTimer);
  const popup = getPopup();
  popup.replaceChildren();
  popup.appendChild(
    createEl("div", "mb-1 text-sm font-medium text-gray-800 dark:text-gray-100", `${c.law_name} ${c.ref}`),
  );
  // 不截斷原文：會切掉關鍵段落，且容器本身可捲動
  const body = createCitationBody(c, "max-h-48", fallbackQuery, only);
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

export function scheduleHidePopup(): void {
  hidePopupTimer = window.setTimeout(() => getPopup().classList.add("hidden"), 180);
}

export function highlightSource(n: number): void {
  const card = document.getElementById(`source-${n}`);
  if (!card) return;
  card.scrollIntoView({ block: "nearest", behavior: "smooth" });
  card.classList.add("ring-2", "ring-brand");
  window.setTimeout(() => card.classList.remove("ring-2", "ring-brand"), 1200);
}

// only：這個標記引用的句段（[n.k1,k2] 的 k），彈窗只標亮這幾段；省略則標亮全部
export function createCitationChip(c: Citation, fallbackQuery = "", only?: number[]): HTMLElement {
  const chip = createEl("span", "citation-chip", String(c.n));
  chip.tabIndex = 0;
  chip.onmouseenter = () => showCitationPopup(chip, c, fallbackQuery, only);
  chip.onmouseleave = () => scheduleHidePopup();
  chip.onfocus = () => showCitationPopup(chip, c, fallbackQuery, only);
  chip.onclick = () => highlightSource(c.n);
  return chip;
}
