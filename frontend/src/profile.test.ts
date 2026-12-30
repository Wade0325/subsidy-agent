import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ProfileData } from "./api";
import { choiceActive, cleanProfile, loadProfile, PROFILE_GROUPS, saveProfile } from "./profile";

let stored: Map<string, string>;

beforeEach(() => {
  stored = new Map();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
  });
});

afterEach(() => vi.unstubAllGlobals());

const shownFields = (profile: ProfileData) =>
  PROFILE_GROUPS.flatMap((group) => group.fields)
    .filter((field) => !field.when || field.when(profile, null))
    .map((field) => field.field);

describe("個人資料存在瀏覽器", () => {
  it("存了讀得回來，0 與 false 也算填過", () => {
    const profile = { age: 28, num_children: 0, owns_home: false };
    saveProfile(profile);
    expect(loadProfile()).toEqual(profile);
  });

  it.each([
    ["不是 JSON", "{"],
    ["別的版本", JSON.stringify({ _v: 0, data: { age: 28 } })],
    ["沒有資料", JSON.stringify({ _v: 1 })],
  ])("讀不懂的內容當作沒填過：%s", (_name, raw) => {
    stored.set("profile", raw);
    expect(loadProfile()).toEqual({});
  });
});

describe("送去掃描的資料", () => {
  it("只去掉沒填的，0 與 false 照送", () => {
    expect(cleanProfile({ age: null, county: undefined, num_children: 0, owns_home: false }))
      .toEqual({ num_children: 0, owns_home: false });
  });
});

describe("選項是不是目前的答案", () => {
  const newlywedAfter115 = { label: "新婚", set: { married: true, newlywed: true, marriage_after_115: true } };

  it("一個選項寫好幾欄時，每一欄都要一致", () => {
    expect(choiceActive(newlywedAfter115, { married: true, newlywed: true, marriage_after_115: true })).toBe(true);
    expect(choiceActive(newlywedAfter115, { married: true, newlywed: true, marriage_after_115: false })).toBe(false);
    expect(choiceActive(newlywedAfter115, {})).toBe(false);
  });
});

describe("只問用得到的欄位", () => {
  it("在職的人不問職訓與失業給付", () => {
    const shown = shownFields({ age: 28, employment_status: "employed" });
    expect(shown).not.toContain("is_daytime_student");
    expect(shown).not.toContain("ei_years");
  });

  it("非自願離職才問就保年資；超過 29 歲不問產業新尖兵", () => {
    expect(shownFields({ age: 28, employment_status: "involuntary_unemployed" }))
      .toEqual(expect.arrayContaining(["pioneer_participated", "ei_years"]));
    const older = shownFields({ age: 30, employment_status: "involuntary_unemployed" });
    expect(older).toContain("ei_years");
    expect(older).not.toContain("pioneer_participated");
  });

  it("住宿式機構的資格：等級未達 4 級或沒評估過才問", () => {
    expect(shownFields({})).toContain("uses_residential_care");
    expect(shownFields({})).not.toContain("residential_basis");
    const living = { uses_residential_care: true };
    expect(shownFields(living)).toContain("residential_basis");
    expect(shownFields({ ...living, care_level: 3 })).toContain("residential_basis");
    expect(shownFields({ ...living, care_level: 4 })).not.toContain("residential_basis");
    expect(shownFields({ uses_residential_care: false, care_level: 3 })).not.toContain("residential_basis");
  });

  it("填了月所得就不必再自評", () => {
    expect(shownFields({})).toContain("income_below_threshold");
    expect(shownFields({ monthly_income_total: 0 })).not.toContain("income_below_threshold");
  });
});
