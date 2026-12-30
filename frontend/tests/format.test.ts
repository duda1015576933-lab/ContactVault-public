import { describe, expect, test } from "vitest";
import {
  calendarDaysBetween,
  dateKey,
  dayLabel,
  daysSince,
  followInfo,
  formatCount,
  formatDate,
  formatFacts,
  formatMessages,
  humanDays,
  initials,
  parseDay,
  splitByKeywords,
  timeOf,
} from "../src/format";

const NOW = new Date(2024, 5, 15, 12, 0, 0); // 2024-06-15

describe("initials", () => {
  test("uses the first unicode character and upper-cases it", () => {
    expect(initials("alice")).toBe("A");
    expect(initials(" 张三 ")).toBe("张");
    expect(initials("😀小明")).toBe("😀");
  });

  test("falls back to ? for empty names", () => {
    expect(initials("")).toBe("?");
    expect(initials("   ")).toBe("?");
  });

  test("strips invisible and zero-width characters before picking first char", () => {
    expect(initials("\u200B张三")).toBe("张");
    expect(initials("\uFEFF\u2060李四")).toBe("李");
    expect(initials("\u2800王五")).toBe("王");
    expect(initials("\u200B\uFEFF\u2800")).toBe("?");
  });
});

describe("parseDay / daysSince", () => {
  test("parses the leading yyyy-mm-dd part", () => {
    const day = parseDay("2024-06-10T23:59:59");
    expect(day?.getFullYear()).toBe(2024);
    expect(day?.getMonth()).toBe(5);
    expect(day?.getDate()).toBe(10);
  });

  test("returns null for missing or malformed values", () => {
    expect(parseDay(null)).toBeNull();
    expect(parseDay("")).toBeNull();
    expect(parseDay("2024/06/10")).toBeNull();
  });

  test("counts whole days between a date and now", () => {
    expect(daysSince("2024-06-10", NOW)).toBe(5);
    expect(daysSince("2024-06-15", NOW)).toBe(0);
    expect(daysSince("2024-06-20", NOW)).toBe(-5);
  });

  test("returns null when the timestamp is unusable", () => {
    expect(daysSince("not-a-date", NOW)).toBeNull();
    expect(daysSince(undefined, NOW)).toBeNull();
  });

  test("ignores the time of day when counting", () => {
    expect(daysSince("2024-06-14T23:59:59", NOW)).toBe(1);
  });
});

describe("followInfo", () => {
  test("no recorded contact", () => {
    expect(followInfo({ last_contact_at: null }, NOW)).toEqual({
      tone: "none",
      label: "未记录接触",
      daysSince: null,
      dueInDays: null,
    });
  });

  test("future dates are never overdue", () => {
    expect(followInfo({ last_contact_at: "2024-06-20" }, NOW)).toEqual({
      tone: "ok",
      label: "日期在未来",
      daysSince: -5,
      dueInDays: null,
    });
  });

  test("without a cycle it just reports elapsed days", () => {
    expect(followInfo({ last_contact_at: "2024-06-10", follow_cycle_days: null }, NOW)).toEqual({
      tone: "ok",
      label: "5 天前",
      daysSince: 5,
      dueInDays: null,
    });
  });

  test.each([0, -3])("non-positive cycle %s is treated as no cycle", (cycle) => {
    const info = followInfo({ last_contact_at: "2024-06-10", follow_cycle_days: cycle }, NOW);
    expect(info.tone).toBe("ok");
    expect(info.dueInDays).toBeNull();
  });

  test("exactly due today", () => {
    expect(followInfo({ last_contact_at: "2024-06-10", follow_cycle_days: 5 }, NOW)).toEqual({
      tone: "due",
      label: "今天到期",
      daysSince: 5,
      dueInDays: 0,
    });
  });

  test("overdue reports absolute overdue days", () => {
    expect(followInfo({ last_contact_at: "2024-06-10", follow_cycle_days: 3 }, NOW)).toEqual({
      tone: "overdue",
      label: "逾期 2 天",
      daysSince: 5,
      dueInDays: -2,
    });
  });

  test("still ok reports remaining days", () => {
    const info = followInfo({ last_contact_at: "2024-06-10", follow_cycle_days: 10 }, NOW);
    expect(info.tone).toBe("ok");
    expect(info.label).toBe("5 天前");
    expect(info.dueInDays).toBe(5);
  });
});

describe("date formatting helpers", () => {
  test("formatDate", () => {
    expect(formatDate("2024-06-01T10:00:00")).toBe("2024.06.01");
    expect(formatDate("2024-6-1")).toBeNull();
    expect(formatDate(null)).toBeNull();
  });

  test("timeOf", () => {
    expect(timeOf("2024-06-01T10:05:00")).toBe("10:05");
    expect(timeOf("2024-06-01 10:05")).toBe("10:05");
    expect(timeOf("2024-06-01")).toBe("");
  });

  test("dateKey", () => {
    expect(dateKey("2024-06-01T10:05:00")).toBe("2024-06-01");
    expect(dateKey("garbage")).toBe("garbage");
  });

  test("dayLabel", () => {
    expect(dayLabel("2024-06-01")).toBe("2024.06.01");
    expect(dayLabel("2024-06")).toBe("2024-06");
  });
});

describe("calendarDaysBetween", () => {
  test("accepts an ISO string", () => {
    expect(calendarDaysBetween("2024-06-20", NOW)).toBe(5);
    expect(calendarDaysBetween("2024-06-10T18:30:00", NOW)).toBe(-5);
  });

  test("accepts a Date and trims its time", () => {
    expect(calendarDaysBetween(new Date(2024, 5, 15, 23, 59), NOW)).toBe(0);
  });
});

describe("humanDays", () => {
  test.each([
    [0, "0 天"],
    [1, "1 天"],
    [59, "59 天"],
    [-5, "5 天"],
    [60, "约 2 个月"],
    [364, "约 12 个月"],
    [365, "约 1 年"],
    [730, "约 2 年"],
  ])("formats %s as %s", (days, expected) => {
    expect(humanDays(days)).toBe(expected);
  });
});

describe("count formatting", () => {
  test("formatCount handles null and grouping", () => {
    expect(formatCount(null)).toBe("0");
    expect(formatCount(undefined)).toBe("0");
    expect(formatCount(1234567)).toBe("1,234,567");
  });

  test("formatMessages and formatFacts append units", () => {
    expect(formatMessages(1200)).toMatch(/1,200 条消息$/);
    expect(formatMessages(null)).toMatch(/0 条消息$/);
    expect(formatFacts(3)).toMatch(/3 条画像$/);
    expect(formatFacts(undefined)).toMatch(/0 条画像$/);
  });
});

describe("splitByKeywords", () => {
  test("returns the whole text when there is no keyword", () => {
    expect(splitByKeywords("hello", "")).toEqual(["hello"]);
    expect(splitByKeywords("hello", "   ")).toEqual(["hello"]);
  });

  test("returns the whole text when nothing matches", () => {
    expect(splitByKeywords("hello", "zzz")).toEqual(["hello"]);
  });

  test("splits around a single hit and keeps the match", () => {
    expect(splitByKeywords("hello world", "world")).toEqual(["hello ", "world"]);
    expect(splitByKeywords("abc", "abc")).toEqual(["abc"]);
  });

  test("is case-insensitive", () => {
    expect(splitByKeywords("Hello World", "hello")).toEqual(["Hello", " World"]);
  });

  test("supports multiple keywords and merges adjacent ranges", () => {
    expect(splitByKeywords("abcd", "ab bc")).toEqual(["abc", "d"]);
  });

  test("merges overlapping ranges into one highlighted block", () => {
    expect(splitByKeywords("abcabc", "bc ab")).toEqual(["abcabc"]);
  });

  test("keeps trailing text after the last match", () => {
    expect(splitByKeywords("one two three", "two")).toEqual(["one ", "two", " three"]);
  });

  test("caps the number of collected ranges at 200", () => {
    const text = "a".repeat(300);
    const parts = splitByKeywords(text, "a");
    expect(parts).toHaveLength(2);
    expect(parts.join("")).toBe(text);
    expect(parts[0]).toHaveLength(200);
  });
});